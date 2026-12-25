/* Being told of things: dispatch sources for pipes, sockets, processes, signals, files and numbers; poll that waits; Core Foundation's file
 * descriptors and sockets in the run loop. */
#import "FoundationMini.h"
typedef __SIZE_TYPE__ size_t;
typedef const void *CFRef;
extern int printf(const char *, ...);
extern int pipe(int *), close(int), fork(void), kill(int, int), getpid(void), open(const char *, int, ...), unlink(const char *), usleep(unsigned), ftruncate(int, long long);
extern long read(int, void *, size_t), write(int, const void *, size_t);
extern void _exit(int);
extern void *signal(int, void *);
extern int waitpid(int, int *, int);
extern int bind(int, const void *, unsigned), listen(int, int), socket(int, int, int), connect(int, const void *, unsigned), getsockname(int, void *, unsigned *);
typedef struct { int fd; short events, revents; } pollfd;
extern int poll(pollfd *, unsigned, int);
extern double CFAbsoluteTimeGetCurrent(void);

typedef struct dispatch_source_s *source_t;
typedef struct dispatch_queue_s *queue_t;
typedef struct dispatch_semaphore_s *sem_t_;
extern const struct { long a; } _dispatch_source_type_read, _dispatch_source_type_write, _dispatch_source_type_proc, _dispatch_source_type_signal,
    _dispatch_source_type_vnode, _dispatch_source_type_data_add, _dispatch_source_type_data_or;
extern source_t dispatch_source_create(const void *, unsigned long, unsigned long, queue_t);
extern void dispatch_source_set_event_handler(source_t, void (^)(void)), dispatch_source_set_cancel_handler(source_t, void (^)(void));
extern void dispatch_resume(void *), dispatch_source_cancel(source_t), dispatch_source_merge_data(source_t, unsigned long);
extern unsigned long dispatch_source_get_data(source_t), dispatch_source_get_handle(source_t), dispatch_source_get_mask(source_t);
extern queue_t dispatch_queue_create(const char *, void *);
extern sem_t_ dispatch_semaphore_create(long);
extern long dispatch_semaphore_wait(sem_t_, unsigned long long), dispatch_semaphore_signal(sem_t_);
extern unsigned long long dispatch_time(unsigned long long, long long);
extern void dispatch_after(unsigned long long, queue_t, void (^)(void));

extern CFRef CFFileDescriptorCreate(CFRef, int, unsigned char, void (*)(CFRef, unsigned long, void *), const void *);
extern void CFFileDescriptorEnableCallBacks(CFRef, unsigned long), CFFileDescriptorInvalidate(CFRef);
extern CFRef CFFileDescriptorCreateRunLoopSource(CFRef, CFRef, long), CFSocketCreateRunLoopSource(CFRef, CFRef, long);
extern int CFFileDescriptorGetNativeDescriptor(CFRef), CFSocketGetNative(CFRef);
extern CFRef CFRunLoopGetCurrent(void);
extern const CFRef kCFRunLoopDefaultMode;
extern void CFRunLoopAddSource(CFRef, CFRef, CFRef), CFRunLoopStop(CFRef);
extern int CFRunLoopRunInMode(CFRef, double, unsigned char);
extern CFRef CFSocketCreateWithNative(CFRef, int, unsigned long, void (*)(CFRef, unsigned long, CFRef, const void *, void *), const void *);
extern const unsigned char *CFDataGetBytePtr(CFRef);
extern long CFDataGetLength(CFRef);
extern void CFSocketInvalidate(CFRef);

static void file_event(CFRef d, unsigned long what, void *info) {
    char text[20];
    long n = read(CFFileDescriptorGetNativeDescriptor(d), text, 20);
    printf("descriptor: %lu %.*s %s\n", what, (int)n, text, (const char *)info);
    static int times;
    if (++times == 2) CFRunLoopStop(CFRunLoopGetCurrent());
    else CFFileDescriptorEnableCallBacks(d, 1);
}

static CFRef connection;
static void socket_event(CFRef s, unsigned long what, CFRef address, const void *data, void *info) {
    if (what == 2) {
        int fd = *(const int *)data;
        printf("accepted: %d, address of %ld bytes\n", fd > 2, CFDataGetLength(address));
        connection = CFSocketCreateWithNative(0, fd, 3, socket_event, 0);
        CFRunLoopAddSource(CFRunLoopGetCurrent(), CFSocketCreateRunLoopSource(0, connection, 0), kCFRunLoopDefaultMode);
    } else if (what == 3) {
        long n = CFDataGetLength(data);
        printf("data: %.*s%s\n", (int)n, CFDataGetBytePtr(data), n ? "" : "(the end)");
        if (!n) CFRunLoopStop(CFRunLoopGetCurrent());
    }
}

int main(void) {
    queue_t q = dispatch_queue_create("events", 0);
    sem_t_ done = dispatch_semaphore_create(0);
    static int p[2];
    pipe(p);
    source_t r = dispatch_source_create(&_dispatch_source_type_read, p[0], 0, q);
    dispatch_source_set_event_handler(r, ^{
        char text[20];
        unsigned long there = dispatch_source_get_data(r);
        long n = read(dispatch_source_get_handle(r) == p[0] ? p[0] : -1, text, 20);
        printf("read: %lu %ld %.*s\n", there, n, n > 0 ? (int)n : 0, text);
        if (!n) dispatch_source_cancel(r);
        dispatch_semaphore_signal(done);
    });
    dispatch_source_set_cancel_handler(r, ^{
        printf("cancelled\n");
        dispatch_semaphore_signal(done);
    });
    dispatch_resume(r);
    write(p[1], "one", 3);
    dispatch_semaphore_wait(done, ~0ULL);
    write(p[1], "three", 5);
    dispatch_semaphore_wait(done, ~0ULL);
    close(p[1]);
    dispatch_semaphore_wait(done, ~0ULL);
    dispatch_semaphore_wait(done, ~0ULL);

    int pid = fork();
    if (!pid) _exit(7);
    source_t c = dispatch_source_create(&_dispatch_source_type_proc, pid, 0x80000000, q);
    dispatch_source_set_event_handler(c, ^{
        int status;
        waitpid(pid, &status, 0);
        printf("process: %lx %d %d\n", dispatch_source_get_data(c), status >> 8, dispatch_source_get_mask(c) == 0x80000000);
        dispatch_semaphore_signal(done);
    });
    dispatch_resume(c);
    dispatch_semaphore_wait(done, ~0ULL);

    signal(30, (void *)1);
    source_t s = dispatch_source_create(&_dispatch_source_type_signal, 30, 0, q);
    dispatch_source_set_event_handler(s, ^{
        printf("signal: %lu\n", dispatch_source_get_data(s));
        dispatch_semaphore_signal(done);
    });
    dispatch_resume(s);
    kill(getpid(), 30);
    dispatch_semaphore_wait(done, ~0ULL);

    int f = open("sourcetest.tmp", 0x602, 0600);
    source_t v = dispatch_source_create(&_dispatch_source_type_vnode, f, 1 | 2 | 4, q);
    dispatch_source_set_event_handler(v, ^{
        unsigned long what = dispatch_source_get_data(v);
        printf("file:%s%s%s\n", what & 1 ? " deleted" : "", what & 2 ? " written" : "", what & 4 ? " longer" : "");
        if (what & 1) dispatch_source_cancel(v);
        dispatch_semaphore_signal(done);
    });
    dispatch_resume(v);
    usleep(20000);
    write(f, "more", 4);
    dispatch_semaphore_wait(done, ~0ULL);
    unlink("sourcetest.tmp");
    dispatch_semaphore_wait(done, ~0ULL);

    source_t a = dispatch_source_create(&_dispatch_source_type_data_add, 0, 0, q);
    __block unsigned long sum = 0;
    dispatch_source_set_event_handler(a, ^{
        sum += dispatch_source_get_data(a);
        if (sum == 60) dispatch_semaphore_signal(done);
    });
    dispatch_source_merge_data(a, 10);
    dispatch_resume(a);
    dispatch_source_merge_data(a, 20);
    dispatch_source_merge_data(a, 30);
    dispatch_semaphore_wait(done, ~0ULL);
    printf("sum: %lu\n", sum);

    pipe(p);
    pollfd w[1] = { { p[0], 1, 0 } };
    double t = CFAbsoluteTimeGetCurrent();
    int n = poll(w, 1, 120);
    t = CFAbsoluteTimeGetCurrent() - t;
    printf("poll: %d after its time %d\n", n, t > 0.11 && t < 1);
    dispatch_after(dispatch_time(0, 30000000), q, ^{ write(p[1], "!", 1); });
    n = poll(w, 1, -1);
    printf("poll: %d %d\n", n, w[0].revents);
    char ch;
    read(p[0], &ch, 1);

    struct { long version; void *info; void *a, *b, *c; } context = { 0, "with its info", 0, 0, 0 };
    CFRef d = CFFileDescriptorCreate(0, p[0], 1, file_event, &context);
    CFRunLoopAddSource(CFRunLoopGetCurrent(), CFFileDescriptorCreateRunLoopSource(0, d, 0), kCFRunLoopDefaultMode);
    CFFileDescriptorEnableCallBacks(d, 1);
    write(p[1], "first", 5);
    dispatch_after(dispatch_time(0, 30000000), q, ^{ write(p[1], "second", 6); });
    int how = CFRunLoopRunInMode(kCFRunLoopDefaultMode, 5, 0);
    printf("the loop was stopped: %d\n", how == 2);
    CFFileDescriptorInvalidate(d);

    unsigned char address[16] = { 16, 2, 0, 0, 127, 0, 0, 1 };
    unsigned size = 16;
    int server = socket(2, 1, 0), client = socket(2, 1, 0);
    bind(server, address, 16), listen(server, 1), getsockname(server, address, &size);
    CFRef ear = CFSocketCreateWithNative(0, server, 2, socket_event, 0);
    CFRunLoopAddSource(CFRunLoopGetCurrent(), CFSocketCreateRunLoopSource(0, ear, 0), kCFRunLoopDefaultMode);
    connect(client, address, 16);
    write(client, "hello", 5);
    dispatch_after(dispatch_time(0, 100000000), q, ^{ close(client); });
    CFRunLoopRunInMode(kCFRunLoopDefaultMode, 5, 0);
    CFSocketInvalidate(ear);
    return 0;
}

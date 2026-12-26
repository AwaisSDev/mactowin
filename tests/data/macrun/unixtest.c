/* Unix-domain sockets: a server thread that blocks in accept and read, and a client, in one program.
   argv[1]: the socket's path. With a second argument: only talk to somebody else's server there. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

struct sockaddr_un { unsigned char len, family; char path[104]; };
extern int socket(int, int, int), bind(int, const void *, unsigned), listen(int, int), accept(int, void *, unsigned *);
extern int connect(int, const void *, unsigned), close(int), unlink(const char *), usleep(unsigned), getsockname(int, void *, unsigned *);
extern long read(int, void *, unsigned long), write(int, const void *, unsigned long);
extern int pthread_create(void **, void *, void *(*)(void *), void *), pthread_join(void *, void **);
extern int *__error(void);
extern int getsockopt(int, int, int, void *, unsigned *), setsockopt(int, int, int, const void *, unsigned), getpeereid(int, unsigned *, unsigned *), getpid(void);
extern unsigned getuid(void), getgid(void);
struct xucred { unsigned version, uid; short count; unsigned groups[16]; };
struct timeval { long seconds; int micro; };
#if defined(__x86_64__)
extern int lstat(const char *, void *) __asm__("_lstat$INODE64");
#else
extern int lstat(const char *, void *);
#endif

static void who(int c) {                                       /* a program and itself */
    struct xucred u;
    unsigned size = sizeof u, uid = 0, gid = 0, small = 4;
    int pid = 0, type = 0, r = getsockopt(c, 0, 1, &u, &size);
    printf("peer %d %u: %d %d %d", r, size, u.version, u.uid == getuid(), u.count > 0 && u.groups[0] == getgid());
    r = getpeereid(c, &uid, &gid);
    printf(", %d %d %d", r, uid == getuid(), gid == getgid());
    r = getsockopt(c, 0, 2, &pid, &small);
    getsockopt(c, 0xffff, 0x1008, &type, &small);
    printf(", %d %d type %d\n", r, pid == getpid(), type);
    struct timeval wait = {0, 80000};
    setsockopt(c, 0xffff, 0x1006, &wait, sizeof wait);
    r = (int)read(c, &uid, 4);
    printf("nothing came: %d %d\n", r, *__error());
    wait.micro = wait.seconds = 0;
    setsockopt(c, 0xffff, 0x1006, &wait, sizeof wait);
}

static struct sockaddr_un address;

static void *serve(void *arg) {
    char b[64];
    int s = *(int *)arg;
    for (int i = 0; i < 2; i++) {
        int c = accept(s, 0, 0);
        long n = read(c, b, sizeof b);                     /* blocks: the client is slow */
        printf("server got %.*s\n", (int)n, b);
        b[0] ^= 0x20;
        write(c, b, n);
        close(c);
    }
    return 0;
}

static void talk(const char *what) {
    char b[64];
    int c = socket(1, 1, 0);
    if (connect(c, &address, sizeof address)) { printf("connect: errno %d\n", *__error()); close(c); return; }
    usleep(20000);
    if (!strcmp(what, "hello")) who(c);
    write(c, what, strlen(what));
    long n = read(c, b, sizeof b), end = read(c, b + 32, 8);
    printf("client got %.*s, then %ld\n", (int)n, b, end);
    close(c);
}

int main(int argc, char **argv) {
    address.family = 1;
    strncpy(address.path, argv[1], sizeof address.path - 1);
    address.len = sizeof address;
    if (argc > 2) { talk("outside"); return 0; }
    talk("nobody");                                        /* no such file yet */
    int s = socket(1, 1, 0);
    printf("bind %d", bind(s, &address, sizeof address));
    printf(" listen %d", listen(s, 5));
    unsigned short about[72];                              /* struct stat: the mode is its third number */
    lstat(address.path, about);
    printf(" a socket: %d", (about[2] & 0170000) == 0140000);
    struct sockaddr_un got;
    unsigned len = sizeof got;
    getsockname(s, &got, &len);
    printf(" name %d again %d\n", strcmp(got.path, address.path), bind(socket(1, 1, 0), &address, sizeof address));
    void *t;
    pthread_create(&t, 0, serve, &s);
    talk("hello");
    talk("world");
    pthread_join(t, 0);
    close(s);
    talk("late");                                          /* the file is there, but nobody listens */
    printf("unlink %d\n", unlink(address.path));
    return 0;
}

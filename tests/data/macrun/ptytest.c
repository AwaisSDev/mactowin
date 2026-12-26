/* Terminals and what programs around them need: pseudo-terminals, sessions, settings, sizes, open files sent through sockets, file
 * locks, stopped children. Run without arguments; with one it is a child of itself. */
typedef unsigned long size_t;
typedef long ssize_t;
extern int printf(const char *, ...), snprintf(char *, size_t, const char *, ...), puts(const char *), fflush(void *);
extern int strcmp(const char *, const char *), strncmp(const char *, const char *, size_t);
extern char *strstr(const char *, const char *), *strchr(const char *, int);
extern size_t strlen(const char *);
extern void *memset(void *, int, size_t);
extern int *__error(void);
extern int open(const char *, int, ...), close(int), dup2(int, int), pipe(int *), unlink(const char *), ioctl(int, unsigned long, ...), flock(int, int);
extern ssize_t read(int, void *, size_t), write(int, const void *, size_t);
extern int fork(void), execl(const char *, const char *, ...), getpid(void), getpgrp(void), getsid(int), kill(int, int), raise(int);
extern int waitpid(int, int *, int), isatty(int), usleep(unsigned), setsid(void);
extern void _exit(int);
extern char *ttyname(int), *ptsname(int);
extern int openpty(int *, int *, char *, void *, void *), forkpty(int *, char *, void *, void *);
extern int posix_openpt(int), grantpt(int), unlockpt(int), tcgetpgrp(int);
typedef struct { unsigned long i, o, c, l; unsigned char cc[20]; unsigned long in, out; } termios;
extern int tcgetattr(int, termios *), tcsetattr(int, int, const termios *);
typedef struct { unsigned short rows, cols, x, y; } winsize;
extern int socketpair(int, int, int, int *);
typedef struct { void *base; size_t len; } iovec;
typedef struct { void *name; unsigned namelen; iovec *iov; int iovlen; void *control; unsigned controllen; int flags; } msghdr;
extern ssize_t sendmsg(int, const msghdr *, int), recvmsg(int, msghdr *, int);

extern int proc_pidpath(int, void *, unsigned);
static char self[1024];

static int child(const char *what) {
    if (!strcmp(what, "tty")) {
        winsize w;
        ioctl(0, 0x40087468, &w);
        printf("child: tty %d%d%d leader %d front %d name %d size %dx%d\n", isatty(0), isatty(1), isatty(2), getsid(0) == getpid(),
               tcgetpgrp(0) == getpgrp(), !strncmp(ttyname(0), "/dev/", 5), w.cols, w.rows);
        fflush(0);
        char line[80];
        ssize_t n = read(0, line, sizeof line);
        printf("child: read %ld: %.*s", (long)n, (int)n, line);
        fflush(0);
        termios t, u;
        tcgetattr(0, &t);
        printf("child: canonical %d echo %d signals %d eof %d intr %d erase %d\n", !!(t.l & 0x100), !!(t.l & 8), !!(t.l & 0x80), t.cc[0], t.cc[8], t.cc[3]);
        fflush(0);
        t.l &= ~(0x100UL | 8);
        t.cc[16] = 1;
        t.cc[17] = 0;
        tcsetattr(0, 0, &t);
        tcgetattr(0, &u);
        printf("child: raw %d %d min %d\n", !!(u.l & 0x100), !!(u.l & 8), u.cc[16]);
        fflush(0);
        n = read(0, line, sizeof line);
        printf("child: key %ld %d\n", (long)n, line[0]);
        ioctl(0, 0x40087468, &w);
        printf("child: now %dx%d\n", w.cols, w.rows);
        return 3;
    }
    if (!strcmp(what, "stop")) {
        raise(17);
        return 5;
    }
    if (!strcmp(what, "send")) {                        /* a file through a socket it was given as its standard input */
        int own[2];
        pipe(own);
        struct { unsigned len; int level, type, fd; } c = { 16, 0xffff, 1, own[0] };
        iovec v = { "y", 1 };
        msghdr s = { 0, 0, &v, 1, &c, 16, 0 };
        write(own[1], "from the child", 14);
        return sendmsg(0, &s, 0) == 1 ? 4 : 8;
    }
    return 9;
}

static size_t have;
static char seen[4000];
static int expect(int fd, const char *what) {          /* reads until it has come */
    while (!strstr(seen, what)) {
        ssize_t n = read(fd, seen + have, sizeof seen - 1 - have);
        if (n <= 0) return 0;
        seen[have += n] = 0;
    }
    return 1;
}

int main(int argc, char **argv) {
    if (argc > 1) return child(argv[1]);
    proc_pidpath(getpid(), self, sizeof self);
    int master, slave, status;
    char name[128];
    winsize w = { 30, 100, 0, 0 };
    printf("openpty: %d", openpty(&master, &slave, name, 0, &w));
    printf(" %d %d %s\n", isatty(master), isatty(slave), !strcmp(name, ttyname(slave)) ? "same name" : name);
    winsize got;
    ioctl(slave, 0x40087468, &got);
    printf("size: %dx%d\n", got.cols, got.rows);
    write(slave, "out\n", 4);
    char text[100];
    ssize_t n = read(master, text, sizeof text);
    printf("through it: %ld %d\n", (long)n, text[3]);  /* \n became \r\n */
    int again = open(name, 2);
    printf("by name: %d %d\n", again > 2, isatty(again));
    close(again), close(slave);
    n = read(master, text, sizeof text);
    printf("closed: %ld\n", (long)n);
    close(master);
    int m = posix_openpt(2);
    printf("ptmx: %d %d %d %d\n", m > 2, grantpt(m), unlockpt(m), !strncmp(ptsname(m), "/dev/tty", 8));
    close(m);
    fflush(0);

    w.rows = 24, w.cols = 80;
    int pid = forkpty(&master, name, 0, &w);
    if (!pid) {
        execl(self, self, "tty", (char *)0);
        _exit(99);
    }
    expect(master, "size 80x24\r\n");                 /* (the whole line: what is typed is echoed at once) */
    write(master, "hello\n", 6);
    expect(master, "raw ");
    expect(master, "min 1");
    w.cols = 132;
    ioctl(master, 0x80087467, &w);
    write(master, "q", 1);
    expect(master, "now ");
    while ((n = read(master, seen + have, sizeof seen - 1 - have)) > 0) seen[have += n] = 0;
    waitpid(pid, &status, 0);
    for (char *p = seen; *p; p++) if (*p != '\r') write(1, p, 1);
    printf("child's status: %d\n", status >> 8);

    int pair[2], pipes[2];
    socketpair(1, 1, 0, pair);
    pipe(pipes);
    struct { unsigned len; int level, type, fd; } c = { 16, 0xffff, 1, pipes[1] }, d;
    char byte = 'x', other = 0;
    iovec v = { &byte, 1 }, r = { &other, 1 };
    msghdr s = { 0, 0, &v, 1, &c, 16, 0 }, g = { 0, 0, &r, 1, &d, 16, 0 };
    memset(&d, 0, sizeof d);
    printf("sent: %ld", (long)sendmsg(pair[0], &s, 0));
    printf(" got: %ld %c, a new descriptor %d\n", (long)recvmsg(pair[1], &g, 0), other, d.fd != pipes[1] && d.fd > 2);
    write(d.fd, "by another way", 14);
    n = read(pipes[0], text, sizeof text);
    printf("the pipe says: %.*s\n", (int)n, text);

    fflush(0);
    pid = fork();
    if (!pid) {
        dup2(pair[0], 0);
        execl(self, self, "send", (char *)0);
        _exit(99);
    }
    g.controllen = 16;
    recvmsg(pair[1], &g, 0);
    n = read(d.fd, text, sizeof text);
    waitpid(pid, &status, 0);
    printf("a child sent: %c, %.*s %d\n", other, (int)n, text, status >> 8);

    unlink("ptytest.lock");
    int l1 = open("ptytest.lock", 0x624, 0600), l2 = open("ptytest.lock", 0x624, 0600);
    printf("locks: %d %d %d", l1 > 2, l2, *__error());
    close(l1);
    l2 = open("ptytest.lock", 2);
    l1 = open("ptytest.lock", 2);
    int first = flock(l1, 2 | 4), second = flock(l2, 2 | 4), error = *__error();
    printf(" %d %d %d", first, second, error);
    flock(l1, 8);
    printf(" %d\n", flock(l2, 2 | 4));
    unlink("ptytest.lock");
    fflush(0);

    pid = fork();
    if (!pid) {
        execl(self, self, "stop", (char *)0);
        _exit(99);
    }
    waitpid(pid, &status, 2);                          /* WUNTRACED */
    printf("stopped: %d %d", status & 0xff, status >> 8 & 0xff);
    kill(pid, 19);
    waitpid(pid, &status, 0);
    printf(", then ended: %d\n", status >> 8);
    return 0;
}

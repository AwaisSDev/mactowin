/* fork, vfork and exec as programs use them. argv[1]: a program that prints its arguments ("say"). */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

extern int fork(void), vfork(void), pipe(int *), dup2(int, int), close(int), waitpid(int, int *, int), chdir(const char *);
extern int execl(const char *, const char *, ...), execv(const char *, char *const *), setenv(const char *, const char *, int);
extern int unsetenv(const char *);
extern void _exit(int);
extern long read(int, void *, unsigned long), write(int, const void *, unsigned long);
extern int dprintf(int, const char *, ...);
extern char *getcwd(char *, unsigned long);

static int global = 1;
static void *(*volatile fill)(void *, int, unsigned long) = memset;      /* (or the compiler leaves it out) */

static void collect(int fd, const char *what) {
    char b[200];
    long n, all = 0;
    while ((n = read(fd, b + all, sizeof b - 1 - all)) > 0) all += n;
    b[all] = 0;
    for (char *p = b; *p; p++) if (*p == '\n') *p = '/';
    printf("%s: %s\n", what, b);
    close(fd);
}

static int __attribute__((noinline)) run(char *program, int use_vfork) {
    int p[2], status = 0;
    pipe(p);
    int pid = use_vfork ? vfork() : fork();
    if (pid == 0) {
        dup2(p[1], 1);
        close(p[0]);
        close(p[1]);
        if (use_vfork) execl(program, "say", "one", "two words", (char *)0);
        char *args[] = {"say", "three", "four", 0};
        setenv("ADDED", "yes", 1);
        execv(program, args);
        _exit(127);
    }
    close(p[1]);
    collect(p[0], use_vfork ? "vfork" : "fork");
    int got = waitpid(pid, &status, 0);
    printf("same pid %d status %d env %s\n", got == pid, status >> 8, getenv("ADDED") ? "changed" : "kept");
    return pid;
}

int main(int argc, char **argv) {
    char here[500], now[500];
    getcwd(here, sizeof here);
    if (argc > 2) {                                        /* the program that is started: say */
        for (int i = 1; i < argc; i++) printf("[%s]", argv[i]);
        printf("\n");
        return 5;
    }
    run(argv[1], 1);
    run(argv[1], 0);
    int *heap = malloc(4000), local = 10, p[2], status = 0;
    heap[7] = 20;
    pipe(p);
    int pid = fork();
    if (!pid) {                                            /* works on its own copies, and never execs */
        global = 100, local = 100, heap[7] = 100;
        free(heap);
        for (int i = 0; i < 500; i++) fill(malloc(4000), 0x55, 4000);
        chdir("/");
        close(p[0]);
        dprintf(p[1], "child sees %d", global);
        _exit(3);
    }
    close(p[1]);
    collect(p[0], "no exec");
    waitpid(pid, &status, 0);
    getcwd(now, sizeof now);
    printf("parent has %d %d %d, status %d, folder %s\n", global, local, heap[7], status >> 8, strcmp(here, now) ? "moved" : "kept");
    long dirty = 0;                                        /* what the child used and nobody had before is still clear */
    for (int i = 0; i < 300; i++) {
        unsigned char *fresh = calloc(1, 6000 + i);
        for (int k = 0; k < 6000 + i; k++) dirty += fresh[k] != 0;
    }
    printf("dirty %ld\n", dirty);
    pid = vfork();
    if (!pid) {
        execl("/no/such/program", "x", (char *)0);
        _exit(127);
    }
    waitpid(pid, &status, 0);
    printf("missing %d, again %d\n", status >> 8, waitpid(pid, &status, 0));
    return 0;
}

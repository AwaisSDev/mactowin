/* Handlers, masks, timers, and signals to a program that was started. argv[1]: a program that waits. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

struct sigaction { void (*handler)(int, void *, void *); unsigned mask; int flags; };
struct itimerval { long again; int again_us; long first; int first_us; };
extern int sigaction(int, const struct sigaction *, struct sigaction *), raise(int), kill(int, int), getpid(void);
extern int sigprocmask(int, const unsigned *, unsigned *), sigsuspend(const unsigned *), sigpending(unsigned *);
extern int sigemptyset(unsigned *), sigaddset(unsigned *, int), sigismember(const unsigned *, int);
extern int setitimer(int, const struct itimerval *, struct itimerval *), usleep(unsigned), waitpid(int, int *, int), fork(void);
extern int execl(const char *, const char *, ...);
extern void (*signal(int, void (*)(int)))(int), _exit(int);
extern unsigned sleep(unsigned);
extern int *__error(void);

static volatile int seen, count;
static void note(int sig, void *info, void *context) { seen = sig * 100 + (info ? *(int *)info : 0); count++; }

int main(int argc, char **argv) {
    struct sigaction a = {note, 0, 0x40}, old;             /* SA_SIGINFO */
    sigaction(30, &a, 0);
    raise(30);
    printf("raised %d\n", seen);
    a.flags = 0, a.handler = note;
    sigaction(31, &a, 0);
    sigaction(31, 0, &old);
    printf("kept %d %d\n", old.handler == note, old.flags);

    unsigned block, before, pending;
    sigemptyset(&block);
    sigaddset(&block, 30);
    printf("member %d %d\n", sigismember(&block, 30), sigismember(&block, 31));
    sigprocmask(1, &block, &before);
    seen = 0;
    kill(getpid(), 30);
    sigpending(&pending);
    printf("blocked %d pending %d", seen, sigismember(&pending, 30));
    int r = sigsuspend(&before);                           /* lets it in, and returns after it */
    printf(", suspended %d errno %d seen %d\n", r, *__error(), seen);
    sigprocmask(3, &before, 0);

    struct itimerval t = {0, 20000, 0, 20000};
    sigaction(14, &a, 0);
    count = 0;
    setitimer(0, &t, 0);
    r = usleep(5000000);
    printf("sleep ended %d errno %d", r, *__error());
    while (count < 3) usleep(5000);
    memset(&t, 0, sizeof t);
    setitimer(0, &t, 0);
    printf(", rang %d\n", count >= 3);

    sigaction(20, &a, 0);
    sigprocmask(1, 0, &before);
    int status = 0, pid = fork();
    if (!pid) { execl(argv[1], argv[1], "30", (char *)0); _exit(127); }
    printf("there %d", kill(pid, 0));
    seen = 0;
    printf(" ended %d", kill(pid, 15));
    while (seen / 100 != 20) sigsuspend(&before);
    printf(" told %d wait %d status %d\n", seen / 100, waitpid(pid, &status, 0) == pid, status & 127);
    printf("gone %d\n", kill(pid, 0));
    signal(31, 0);
    fflush(stdout);
    raise(31);
    printf("not reached\n");
    return 0;
}

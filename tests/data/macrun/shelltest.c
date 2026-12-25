/* What a shell does: children that change how signals are handled without changing it for their parent, which hears of their ends. */
extern int printf(const char *, ...), fflush(void *), fork(void), waitpid(int, int *, int), execl(const char *, const char *, ...), getpid(void);
extern int sigprocmask(int, const unsigned *, unsigned *), sigsuspend(const unsigned *), open(const char *, int, ...), proc_pidpath(int, void *, unsigned);
extern long read(int, void *, unsigned long), write(int, const void *, unsigned long);
extern void *signal(int, void *);
extern char *setlocale(int, const char *), *nl_langinfo(int);
extern int setenv(const char *, const char *, int);
extern void _exit(int);
extern int __mb_cur_max;
static volatile int told;
static void ended(int n) { told += n == 20; }

int main(int argc, char **argv) {
    if (argc > 1) return 6;
    static char self[1024];
    proc_pidpath(getpid(), self, sizeof self);
    unsigned block = 1u << 19, before, status = 0;
    signal(20, ended);
    sigprocmask(1, &block, &before);
    for (int i = 0; i < 2; i++) {
        fflush(0);
        int pid = fork();
        if (!pid) {
            signal(20, 0);
            sigprocmask(3, &before, 0);
            if (i) execl(self, self, "child", (char *)0);
            _exit(5);
        }
        while (told == i) sigsuspend(&before);
        waitpid(pid, (int *)&status, 0);
        printf("told %d, status %d\n", told, status >> 8);
    }
    char c[4] = "abc";
    int n = open("/dev/null", 1), z = open("/dev/zero", 0), r = open("/dev/urandom", 0), e = open("/dev/null", 0);
    long a = write(n, c, 3), b = read(z, c, 2), d = read(r, c + 2, 1), f = read(e, c, 1);
    printf("devices: %ld %ld %d%d %ld %ld\n", a, b, c[0], c[1], d, f);
    setenv("LC_ALL", "de_DE.UTF-8", 1);
    printf("locale: %s", setlocale(0, 0));
    printf(" %s", setlocale(2, ""));
    printf(" %s %s %d\n", setlocale(0, 0), nl_langinfo(0), __mb_cur_max);
    return 0;
}

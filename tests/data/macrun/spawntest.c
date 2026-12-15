/* posix_spawn a macOS program with its stdout on a pipe; check its output and exit status. */
typedef unsigned long size_t;
typedef long ssize_t;
typedef int pid_t;
typedef void *posix_spawn_file_actions_t;
int printf(const char *, ...);
int pipe(int[2]);
int close(int);
ssize_t read(int, void *, size_t);
char *strstr(const char *, const char *);
int posix_spawn_file_actions_init(posix_spawn_file_actions_t *);
int posix_spawn_file_actions_adddup2(posix_spawn_file_actions_t *, int, int);
int posix_spawn_file_actions_addclose(posix_spawn_file_actions_t *, int);
int posix_spawn_file_actions_destroy(posix_spawn_file_actions_t *);
int posix_spawn(pid_t *, const char *, const posix_spawn_file_actions_t *, const void *, char *const[], char *const[]);
pid_t waitpid(pid_t, int *, int);
extern char **environ;

int main(int argc, char **argv)
{
    if (argc < 2) { printf("usage: spawntest <program>\n"); return 2; }
    int fds[2];
    pipe(fds);
    posix_spawn_file_actions_t fa;
    posix_spawn_file_actions_init(&fa);
    posix_spawn_file_actions_adddup2(&fa, fds[1], 1);
    posix_spawn_file_actions_addclose(&fa, fds[0]);
    char *args[] = {argv[1], "from-parent", 0};
    pid_t pid;
    int rc = posix_spawn(&pid, argv[1], &fa, 0, args, environ);
    posix_spawn_file_actions_destroy(&fa);
    close(fds[1]);
    if (rc) { printf("spawn failed: %d\n", rc); return 1; }
    char buf[4096];
    size_t got = 0;
    ssize_t n;
    while ((n = read(fds[0], buf + got, sizeof buf - 1 - got)) > 0) got += (size_t)n;
    buf[got] = 0;
    int status = 0;
    pid_t w = waitpid(pid, &status, 0);
    int code = (status >> 8) & 0xff;
    int ok = w == pid && code == 7 && strstr(buf, "argv[1] = from-parent") != 0;
    printf("child exit %d, read %d bytes: %s\n", code, (int)got, ok ? "SPAWN OK" : "SPAWN BROKEN");
    return ok ? 0 : 1;
}

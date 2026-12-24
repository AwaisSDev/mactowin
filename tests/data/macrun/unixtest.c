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

/* Whose files are, what may be done with them, and when they were changed. (argument: an empty folder) */
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* as in macOS's headers */
struct moment { long seconds; int micro; };
struct instant { long seconds, nano; };
struct stat {
    int st_dev;
    unsigned short st_mode, st_nlink;
    unsigned long long st_ino;
    unsigned st_uid, st_gid;
    int st_rdev;
    struct instant st_atimespec, st_mtimespec, st_ctimespec, st_birthtimespec;
    long long st_size, st_blocks;
    int st_blksize;
    unsigned st_flags, st_gen;
    int spare;
    long long more[2];
};
enum { O_RDONLY, O_WRONLY, O_RDWR, O_CREAT = 0x200, O_EXCL = 0x800 };
#if defined(__x86_64__)
#define NEW(name) __asm__("_" name "$INODE64")
#else
#define NEW(name)
#endif
extern int stat(const char *, struct stat *) NEW("stat"), fstat(int, struct stat *) NEW("fstat");
extern int open(const char *, int, ...), close(int), chdir(const char *);
extern long write(int, const void *, unsigned long);
extern unsigned getuid(void);
extern int utimes(const char *, const struct moment *), futimens(int, const struct instant *), utimensat(int, const char *, const struct instant *, int);
extern int fchmod(int, unsigned short), chmod(const char *, unsigned short), mkdir(const char *, unsigned short), fchmodat(int, const char *, unsigned short, int);
extern unsigned short umask(unsigned short);
extern int mkstemp(char *);

static struct stat s;
static void show(const char *what, const char *path) {
    if (stat(path, &s)) { printf("%s: error %d\n", what, errno); return; }
    printf("%s: %o %s\n", what, s.st_mode & 0177777, s.st_uid == getuid() ? "mine" : "not mine");
}

int main(int argc, char **argv) {
    if (chdir(argv[1])) return 1;
    int fd = open("private", O_CREAT | O_EXCL | O_RDWR, 0600);
    fstat(fd, &s);
    printf("open: %o %s\n", s.st_mode & 0177777, s.st_uid == getuid() ? "mine" : "not mine");
    show("again", "private");
    write(fd, "text", 4);
    printf("fchmod %d\n", fchmod(fd, 0755));
    show("may run", "private");
    struct instant at[2] = {{1000000000, 123456700}, {1100000000, 987654300}};
    printf("futimens %d\n", futimens(fd, at));
    close(fd);
    stat("private", &s);
    printf("changed %ld.%09ld read %ld\n", (long)s.st_mtimespec.seconds, (long)s.st_mtimespec.nano, (long)s.st_atimespec.seconds);
    printf("chmod %d\n", chmod("private", 0400));
    show("nobody writes", "private");
    fd = open("private", O_RDWR);
    printf("still there: %d\n", (stat("private", &s), (int)s.st_size));
    if (fd >= 0) close(fd);
    chmod("private", 0640);
    show("group reads", "private");
    stat("private", &s);
    printf("not changed by that: %ld\n", (long)s.st_mtimespec.seconds);

    close(open("usual", O_CREAT | O_WRONLY, 0666));
    show("usual", "usual");
    unsigned short before = umask(077);
    close(open("masked", O_CREAT | O_WRONLY, 0666));
    show("masked", "masked");
    mkdir("folder", 0777);
    show("folder", "folder");
    printf("umask %o then %o\n", before, umask(before));
    mkdir("other", 0755);
    show("other", "other");
    fchmodat(-2, "other", 0700, 0);
    show("closed", "other");

    char name[] = "tmp-XXXXXX";
    close(mkstemp(name));
    show("mkstemp", name);
    struct moment old[2] = {{500000000, 5}, {600000000, 250000}};
    printf("utimes %d", utimes("usual", old));
    stat("usual", &s);
    printf(" %ld.%06ld\n", (long)s.st_mtimespec.seconds, (long)s.st_mtimespec.nano / 1000);
    struct instant leave[2] = {{0, -2}, {700000000, 0}};
    utimensat(-2, "usual", leave, 0);
    stat("usual", &s);
    printf("read %ld changed %ld\n", (long)s.st_atimespec.seconds, (long)s.st_mtimespec.seconds);
    printf("nothing there: %d", utimes("nowhere", old));
    printf(" %d\n", errno);
    return 0;
}

/* What differs between a Mac with Apple silicon and one with an Intel processor, and the names only the latter has. */
#include <stdio.h>
#include <string.h>

/* struct stat with 64-bit inode numbers, as both processors have it today */
struct stat { int dev; unsigned short mode, nlink; unsigned long long ino; unsigned uid, gid; int rdev, pad;
              long long times[8], size, blocks; int blksize; unsigned flags, gen; int spare; long long more[2]; };
#define KIND(s) ((s).mode & 0170000)

int getpagesize(void);
extern unsigned long vm_page_size;
int uname(void *);
int sysctlbyname(const char *, void *, size_t *, void *, size_t);
#ifdef __x86_64__
int stat64(const char *, struct stat *);
int lstat64(const char *, struct stat *);
int getmntinfo64(void **, int);
#else
int stat64(const char *, struct stat *) __asm("_stat");
int lstat64(const char *, struct stat *) __asm("_lstat");
#endif

int main(int argc, char **argv) {
    static char names[5 * 256];
    char machine[32] = "";
    size_t n = sizeof machine;
    struct stat a, b;
    uname(names);
    sysctlbyname("hw.machine", machine, &n, 0, 0);
    printf("%s %s %lu %d\n", names + 4 * 256, machine, vm_page_size, getpagesize());
    int r = stat64(argv[1], &a), s = lstat64(argv[1], &b);
    printf("%d %d file %d link %d size %lld\n", r, s, KIND(a) == 0100000, KIND(b) == 0120000, a.size);
#ifdef __x86_64__
    void *mounts = 0;
    int count = getmntinfo64(&mounts, 0);
    printf("mounts %d %d\n", count > 0, mounts != 0);
#endif
    return 0;
}

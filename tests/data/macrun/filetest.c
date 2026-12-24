/* Walking directories (fts), names of protocols and services, and small helpers. argv[1]: a folder to walk. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>


/* as in macOS's <fts.h> */
typedef struct _ftsent {
    struct _ftsent *cycle, *parent, *link;
    long number;
    void *pointer;
    char *accpath, *path;
    int err, symfd;
    unsigned short pathlen, namelen;
    unsigned long long ino;
    int dev;
    unsigned short nlink;
    short level;
    unsigned short info, flags, instr;
    void *statp;
    char name[1];
} FTSENT;
extern void *fts_open(char *const *, int, int (*)(const FTSENT **, const FTSENT **));
extern FTSENT *fts_read(void *), *fts_children(void *, int);
extern int fts_set(void *, FTSENT *, int), fts_close(void *);

struct tm { int tm_sec, tm_min, tm_hour, tm_mday, tm_mon, tm_year, tm_wday, tm_yday, tm_isdst; long off; char *zone; };
struct protoent { char *name, **aliases; int proto; };
struct servent { char *name, **aliases; int port; char *proto; };
extern struct protoent *getprotobynumber(int);
extern struct servent *getservbyname(const char *, const char *);
extern char *strnstr(const char *, const char *, unsigned long), *strptime_l(const char *, const char *, struct tm *, void *);
extern unsigned char *CC_MD4(const void *, unsigned, unsigned char *);
struct ifaddrs { struct ifaddrs *next; char *name; unsigned flags; void *addr, *mask, *dst, *data; };
extern int getifaddrs(struct ifaddrs **);
extern void freeifaddrs(struct ifaddrs *);

static int backwards(const FTSENT **a, const FTSENT **b) { return strcmp((*b)->name, (*a)->name); }

int main(int argc, char **argv) {
    char *paths[] = {argv[1], 0};
    FTSENT *e;
    void *walk = fts_open(paths, 0x10 | 4, 0);             /* PHYSICAL, NOCHDIR */
    while ((e = fts_read(walk))) {
        if (e->info == 1) e->number = 7 + e->level;        /* kept until the folder is left again */
        printf("%d %d %s %ld%s\n", e->info, e->level, e->level ? e->name : "root", e->info == 6 ? e->number : 0,
               e->path[e->pathlen] || e->name[e->namelen] ? " length?" : "");
        if (!strcmp(e->name, "skipped") && e->info == 1) fts_set(walk, e, 4);
    }
    fts_close(walk);

    walk = fts_open(paths, 0x10 | 4, backwards);
    printf("sorted:");
    while ((e = fts_read(walk)))
        if (e->info != 6 && e->level) printf(" %s", e->name);
    printf("\n");
    fts_close(walk);

    walk = fts_open(paths, 0x10 | 4, 0);
    fts_read(walk);
    printf("children:");
    for (e = fts_children(walk, 0); e; e = e->link) printf(" %s", e->name);
    printf("\n");
    fts_close(walk);

    struct protoent *p = getprotobynumber(6);
    struct servent *s = getservbyname("http", "tcp");
    printf("%s %s %d\n", p->name, p->aliases[0], p->proto);
    printf("%s %d %s\n", s ? s->name : "http", s ? (s->port & 0xff) << 8 | (s->port >> 8 & 0xff) : 80, s ? s->proto : "tcp");
    const char *text = "find the needle here";
    printf("%d %d\n", (int)(strnstr(text, "needle", 20) - text), strnstr(text, "needle", 12) == 0);
    struct tm t;
    memset(&t, 0, sizeof t);
    char *rest = strptime_l("2024-02-29 13:05:09 rest", "%F %T", &t, 0);
    printf("%d-%d-%d %d:%d:%d [%s]\n", t.tm_year, t.tm_mon, t.tm_mday, t.tm_hour, t.tm_min, t.tm_sec,
           rest ? rest : "none");
    unsigned char d[16];
    CC_MD4("abc", 3, d);
    for (int i = 0; i < 16; i++) printf("%02x", d[i]);
    unsigned __int128 big = ((unsigned __int128)1 << 100) + argc;
    printf(" %.0f\n", (double)big / 1099511627776.0);
    struct ifaddrs *list = 0;
    printf("%d %s %s\n", getifaddrs(&list), list->name, list->flags & 8 ? "loopback" : "?");
    freeifaddrs(list);
    return 0;
}

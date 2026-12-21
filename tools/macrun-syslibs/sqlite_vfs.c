/* SQLite's file system layer for emulated macOS programs (SQLITE_OS_OTHER).
 *
 * Files go through libSystem's calls, which mactowin answers. Locks are taken by the host, on the bytes and in
 * the order SQLite uses on Windows and Unix, so other programs of the host's can share the database safely.
 * Write-ahead logging works between the connections of one program: its index is plain memory, and a lock on
 * the -shm file keeps other programs out meanwhile. */
#include "sqlite3.h"
#include <string.h>

/* Darwin's libSystem, as mactowin implements it */
int open(const char *, int, ...);
int close(int);
long pread(int, void *, unsigned long, long);
long pwrite(int, const void *, unsigned long, long);
long lseek(int, long, int);
int ftruncate(int, long);
int fsync(int);
int unlink(const char *);
int access(const char *, int);
char *getcwd(char *, unsigned long);
char *getenv(const char *);
int usleep(unsigned);
void arc4random_buf(void *, unsigned long);
struct darwin_timeval { long sec; int usec; };
int gettimeofday(struct darwin_timeval *, void *);
int *__error(void);
/* mactowin's own: lock (1 shared, 2 exclusive) or unlock (0) bytes of an open file, without waiting; 0 if done */
int mactowin_lock_bytes(int fd, long offset, long size, int kind);

enum { RDONLY = 0, RDWR = 2, CREAT = 0x200, EXCL = 0x800, NOT_THERE = 2 };
enum { PENDING = 0x40000000, RESERVED = PENDING + 1, SHARED = PENDING + 2, SHARED_SIZE = 510 };
enum { MAX_PATH = 1024 };

typedef struct Index Index;       /* the shared index of a database in WAL mode */
struct Index {
    Index *next;
    char *path;
    int fd, refs, regions, size;
    void **region;
    int shared[SQLITE_SHM_NLOCK];
    void *owner[SQLITE_SHM_NLOCK];
};
static Index *indexes;

typedef struct {
    sqlite3_file base;
    int fd, level, readonly, delete_on_close;
    char *path;
    Index *index;
    unsigned shared_mask;
} File;

static void enter(void) { sqlite3_mutex_enter(sqlite3_mutex_alloc(SQLITE_MUTEX_STATIC_VFS1)); }
static void leave(void) { sqlite3_mutex_leave(sqlite3_mutex_alloc(SQLITE_MUTEX_STATIC_VFS1)); }

/* ------------------------------------------------------------------ reading and writing */

static int file_read(sqlite3_file *file, void *buf, int n, sqlite3_int64 at) {
    File *f = (File *)file;
    int got = 0;
    while (got < n) {
        long r = pread(f->fd, (char *)buf + got, n - got, at + got);
        if (r < 0) return SQLITE_IOERR_READ;
        if (r == 0) break;
        got += r;
    }
    if (got == n) return SQLITE_OK;
    memset((char *)buf + got, 0, n - got);
    return SQLITE_IOERR_SHORT_READ;
}

static int file_write(sqlite3_file *file, const void *buf, int n, sqlite3_int64 at) {
    File *f = (File *)file;
    int done = 0;
    while (done < n) {
        long r = pwrite(f->fd, (const char *)buf + done, n - done, at + done);
        if (r <= 0) return *__error() == 28 ? SQLITE_FULL : SQLITE_IOERR_WRITE;
        done += r;
    }
    return SQLITE_OK;
}

static int file_truncate(sqlite3_file *f, sqlite3_int64 size) {
    return ftruncate(((File *)f)->fd, size) ? SQLITE_IOERR_TRUNCATE : SQLITE_OK;
}

static int file_sync(sqlite3_file *f, int flags) { return fsync(((File *)f)->fd) ? SQLITE_IOERR_FSYNC : SQLITE_OK; }

static int file_size(sqlite3_file *f, sqlite3_int64 *size) {
    long end = lseek(((File *)f)->fd, 0, 2);
    if (end < 0) return SQLITE_IOERR_FSTAT;
    *size = end;
    return SQLITE_OK;
}

/* ------------------------------------------------------------------ locks */

static int lock(File *f, long at, long size, int kind) { return mactowin_lock_bytes(f->fd, at, size, kind) == 0; }

static int file_lock(sqlite3_file *file, int level) {
    File *f = (File *)file;
    int ok = 1, pending = 0, reached = f->level;
    if (f->level >= level) return SQLITE_OK;
    if (f->level == SQLITE_LOCK_NONE || (level == SQLITE_LOCK_EXCLUSIVE && f->level <= SQLITE_LOCK_RESERVED)) {
        /* new readers wait while somebody holds the pending byte, so a writer gets its turn */
        for (int tries = 3; !(ok = lock(f, PENDING, 1, f->readonly ? 1 : 2)) && --tries; ) usleep(1000);
        pending = ok;
    }
    if (ok && level == SQLITE_LOCK_SHARED) {
        ok = lock(f, SHARED, SHARED_SIZE, 1);
        if (ok) reached = SQLITE_LOCK_SHARED;
    }
    if (ok && level == SQLITE_LOCK_RESERVED) {
        ok = lock(f, RESERVED, 1, 2);
        if (ok) reached = SQLITE_LOCK_RESERVED;
    }
    if (ok && level == SQLITE_LOCK_EXCLUSIVE) {
        reached = SQLITE_LOCK_PENDING;
        pending = 0;                                       /* kept until unlocked */
        lock(f, SHARED, SHARED_SIZE, 0);
        ok = lock(f, SHARED, SHARED_SIZE, 2);
        if (ok) reached = SQLITE_LOCK_EXCLUSIVE;
        else lock(f, SHARED, SHARED_SIZE, 1);
    }
    if (pending) lock(f, PENDING, 1, 0);
    f->level = reached;
    return ok ? SQLITE_OK : SQLITE_BUSY;
}

static int file_unlock(sqlite3_file *file, int level) {
    File *f = (File *)file;
    int had = f->level, r = SQLITE_OK;
    if (had <= level) return SQLITE_OK;
    if (had >= SQLITE_LOCK_EXCLUSIVE) {
        lock(f, SHARED, SHARED_SIZE, 0);
        if (level == SQLITE_LOCK_SHARED && !lock(f, SHARED, SHARED_SIZE, 1)) r = SQLITE_IOERR_UNLOCK;
    }
    if (had >= SQLITE_LOCK_RESERVED) lock(f, RESERVED, 1, 0);
    if (level == SQLITE_LOCK_NONE && had < SQLITE_LOCK_EXCLUSIVE) lock(f, SHARED, SHARED_SIZE, 0);
    if (had >= SQLITE_LOCK_PENDING) lock(f, PENDING, 1, 0);
    f->level = level;
    return r;
}

static int file_check_reserved(sqlite3_file *file, int *out) {
    File *f = (File *)file;
    *out = f->level >= SQLITE_LOCK_RESERVED;
    if (!*out) {
        *out = !lock(f, RESERVED, 1, f->readonly ? 1 : 2);
        if (!*out) lock(f, RESERVED, 1, 0);
    }
    return SQLITE_OK;
}

/* ------------------------------------------------------------------ the shared index (WAL) */

static int index_open(File *f) {
    int r = SQLITE_OK;
    enter();
    Index *x = indexes;
    while (x && strcmp(x->path, f->path)) x = x->next;
    if (!x) {
        char *name = sqlite3_mprintf("%s-shm", f->path);
        x = sqlite3_malloc(sizeof *x);
        if (!x || !name) {
            sqlite3_free(x);
            sqlite3_free(name);
            leave();
            return SQLITE_NOMEM;
        }
        memset(x, 0, sizeof *x);
        x->path = sqlite3_mprintf("%s", f->path);
        x->fd = open(name, RDWR | CREAT, 0644);
        sqlite3_free(name);
        if (x->fd < 0) r = SQLITE_CANTOPEN;
        else if (mactowin_lock_bytes(x->fd, 0, 256, 2)) r = SQLITE_BUSY;        /* another program has it */
        if (r != SQLITE_OK) {
            if (x->fd >= 0) close(x->fd);
            sqlite3_free(x->path);
            sqlite3_free(x);
            leave();
            return r;
        }
        x->next = indexes;
        indexes = x;
    }
    x->refs++;
    f->index = x;
    leave();
    return r;
}

static int file_shm_map(sqlite3_file *file, int region, int size, int extend, void volatile **out) {
    File *f = (File *)file;
    *out = 0;
    if (!f->index) {
        int r = index_open(f);
        if (r != SQLITE_OK) return r;
    }
    Index *x = f->index;
    int r = SQLITE_OK;
    enter();
    if (region >= x->regions && extend) {
        void **more = sqlite3_realloc(x->region, (region + 1) * sizeof(void *));
        if (more) {
            x->region = more;
            while (x->regions <= region) {
                void *p = sqlite3_malloc(size);
                if (!p) break;
                memset(p, 0, size);
                x->region[x->regions++] = p;
            }
        }
        if (region >= x->regions) r = SQLITE_NOMEM;
    }
    if (region < x->regions) *out = x->region[region];
    leave();
    return r;
}

static int file_shm_lock(sqlite3_file *file, int at, int n, int flags) {
    File *f = (File *)file;
    Index *x = f->index;
    unsigned mask = ((1u << n) - 1) << at;
    int r = SQLITE_OK;
    if (!x) return SQLITE_IOERR_SHMLOCK;
    enter();
    if (flags & SQLITE_SHM_UNLOCK) {
        for (int i = at; i < at + n; i++) {
            if (x->owner[i] == f) x->owner[i] = 0;
            if (f->shared_mask >> i & 1) x->shared[i]--;
        }
        f->shared_mask &= ~mask;
    } else if (flags & SQLITE_SHM_SHARED) {
        for (int i = at; i < at + n; i++) if (x->owner[i] && x->owner[i] != f) r = SQLITE_BUSY;
        for (int i = at; r == SQLITE_OK && i < at + n; i++) if (!(f->shared_mask >> i & 1)) x->shared[i]++;
        if (r == SQLITE_OK) f->shared_mask |= mask;
    } else {
        for (int i = at; i < at + n; i++)
            if ((x->owner[i] && x->owner[i] != f) || x->shared[i] > (int)(f->shared_mask >> i & 1)) r = SQLITE_BUSY;
        for (int i = at; r == SQLITE_OK && i < at + n; i++) x->owner[i] = f;
    }
    leave();
    return r;
}

static void file_shm_barrier(sqlite3_file *f) {
    __sync_synchronize();
    enter();
    leave();
}

static int file_shm_unmap(sqlite3_file *file, int delete) {
    File *f = (File *)file;
    Index *x = f->index;
    if (!x) return SQLITE_OK;
    file_shm_lock(file, 0, SQLITE_SHM_NLOCK, SQLITE_SHM_UNLOCK);
    enter();
    f->index = 0;
    if (--x->refs == 0) {
        Index **p = &indexes;
        while (*p != x) p = &(*p)->next;
        *p = x->next;
        close(x->fd);
        char *name = sqlite3_mprintf("%s-shm", x->path);
        if (name && delete) unlink(name);
        sqlite3_free(name);
        for (int i = 0; i < x->regions; i++) sqlite3_free(x->region[i]);
        sqlite3_free(x->region);
        sqlite3_free(x->path);
        sqlite3_free(x);
    }
    leave();
    return SQLITE_OK;
}

/* ------------------------------------------------------------------ files */

static int file_close(sqlite3_file *file) {
    File *f = (File *)file;
    file_shm_unmap(file, 0);
    file_unlock(file, SQLITE_LOCK_NONE);
    if (f->fd >= 0) close(f->fd);
    if (f->delete_on_close) unlink(f->path);
    sqlite3_free(f->path);
    f->base.pMethods = 0;
    return SQLITE_OK;
}

static int file_control(sqlite3_file *f, int op, void *arg) {
    if (op == SQLITE_FCNTL_LOCKSTATE) {
        *(int *)arg = ((File *)f)->level;
        return SQLITE_OK;
    }
    return SQLITE_NOTFOUND;
}

static int file_sector(sqlite3_file *f) { return 4096; }
static int file_traits(sqlite3_file *f) {
    return SQLITE_IOCAP_POWERSAFE_OVERWRITE | SQLITE_IOCAP_UNDELETABLE_WHEN_OPEN;
}

static const sqlite3_io_methods methods = {
    2, file_close, file_read, file_write, file_truncate, file_sync, file_size, file_lock, file_unlock,
    file_check_reserved, file_control, file_sector, file_traits, file_shm_map, file_shm_lock, file_shm_barrier,
    file_shm_unmap,
};

static int vfs_open(sqlite3_vfs *vfs, const char *name, sqlite3_file *file, int flags, int *out) {
    File *f = (File *)file;
    memset(f, 0, sizeof *f);
    f->delete_on_close = (flags & SQLITE_OPEN_DELETEONCLOSE) != 0;
    if (name) {
        f->path = sqlite3_mprintf("%s", name);
    } else {
        unsigned long id;
        const char *dir = getenv("TMPDIR");
        arc4random_buf(&id, sizeof id);
        f->path = sqlite3_mprintf("%s/etilqs_%016llx", dir && *dir ? dir : "/tmp", id);
        f->delete_on_close = 1;
    }
    if (!f->path) return SQLITE_NOMEM;
    int how = flags & SQLITE_OPEN_READWRITE ? RDWR : RDONLY;
    if (flags & SQLITE_OPEN_CREATE) how |= CREAT;
    if (flags & SQLITE_OPEN_EXCLUSIVE) how |= EXCL;
    f->fd = open(f->path, how, 0644);
    if (f->fd < 0 && how & RDWR && !(flags & SQLITE_OPEN_EXCLUSIVE)) {     /* perhaps it can be read */
        f->fd = open(f->path, RDONLY);
        flags = (flags & ~(SQLITE_OPEN_READWRITE | SQLITE_OPEN_CREATE)) | SQLITE_OPEN_READONLY;
    }
    if (f->fd < 0) {
        sqlite3_free(f->path);
        return SQLITE_CANTOPEN;
    }
    f->readonly = !(flags & SQLITE_OPEN_READWRITE);
    if (out) *out = flags;
    f->base.pMethods = &methods;
    return SQLITE_OK;
}

static int vfs_delete(sqlite3_vfs *vfs, const char *name, int sync) {
    if (unlink(name) == 0) return SQLITE_OK;
    return *__error() == NOT_THERE ? SQLITE_IOERR_DELETE_NOENT : SQLITE_IOERR_DELETE;
}

static int vfs_access(sqlite3_vfs *vfs, const char *name, int flags, int *out) {
    if (flags == SQLITE_ACCESS_EXISTS) {              /* an empty journal counts as none */
        int fd = open(name, RDONLY);
        *out = fd >= 0 ? lseek(fd, 0, 2) > 0 : access(name, 0) == 0;
        if (fd >= 0) close(fd);
    } else {
        *out = access(name, 6) == 0;                  /* R_OK | W_OK */
    }
    return SQLITE_OK;
}

static int vfs_full_path(sqlite3_vfs *vfs, const char *name, int n, char *out) {
    char here[MAX_PATH] = "";
    if (name[0] != '/' && !getcwd(here, sizeof here)) return SQLITE_CANTOPEN;
    while (name[0] == '.' && name[1] == '/') name += 2;
    sqlite3_snprintf(n, out, name[0] == '/' ? "%s%s" : "%s/%s", here, name);
    return strlen(here) + strlen(name) + 2 > (unsigned long)n ? SQLITE_CANTOPEN : SQLITE_OK;
}

static int vfs_random(sqlite3_vfs *vfs, int n, char *out) {
    arc4random_buf(out, n);
    return n;
}

static int vfs_sleep(sqlite3_vfs *vfs, int us) {
    usleep(us);
    return us;
}

static int vfs_time64(sqlite3_vfs *vfs, sqlite3_int64 *out) {
    struct darwin_timeval t;
    gettimeofday(&t, 0);
    *out = 24405875LL * 8640000 + t.sec * 1000LL + t.usec / 1000;             /* ms since noon, 4714 BC */
    return SQLITE_OK;
}

static int vfs_time(sqlite3_vfs *vfs, double *out) {
    sqlite3_int64 ms;
    vfs_time64(vfs, &ms);
    *out = ms / 86400000.0;
    return SQLITE_OK;
}

static int vfs_error(sqlite3_vfs *vfs, int n, char *out) { return *__error(); }

static void *no_open(sqlite3_vfs *vfs, const char *name) { return 0; }
static void no_error(sqlite3_vfs *vfs, int n, char *out) {
    sqlite3_snprintf(n, out, "extensions cannot be loaded");
}
static void (*no_sym(sqlite3_vfs *vfs, void *handle, const char *name))(void) { return 0; }
static void no_close(sqlite3_vfs *vfs, void *handle) {}

static sqlite3_vfs unix_vfs = {
    2, sizeof(File), MAX_PATH, 0, "unix", 0, vfs_open, vfs_delete, vfs_access, vfs_full_path, no_open, no_error,
    no_sym, no_close, vfs_random, vfs_sleep, vfs_time, vfs_error, vfs_time64,
};

int sqlite3_os_init(void) { return sqlite3_vfs_register(&unix_vfs, 1); }
int sqlite3_os_end(void) { return SQLITE_OK; }

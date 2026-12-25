/* The libraries of /usr/lib that maclayer bundles: SQLite, zlib, bzip2. Files are left for the test to read back. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct sqlite3 sqlite3;
typedef struct sqlite3_stmt sqlite3_stmt;
extern const char *sqlite3_libversion(void), *sqlite3_errmsg(sqlite3 *);
extern int sqlite3_open(const char *, sqlite3 **), sqlite3_close(sqlite3 *);
extern int sqlite3_exec(sqlite3 *, const char *, int (*)(void *, int, char **, char **), void *, char **);
extern int sqlite3_prepare_v2(sqlite3 *, const char *, int, sqlite3_stmt **, const char **);
extern int sqlite3_bind_int(sqlite3_stmt *, int, int), sqlite3_bind_text(sqlite3_stmt *, int, const char *, int, void *);
extern int sqlite3_step(sqlite3_stmt *), sqlite3_reset(sqlite3_stmt *), sqlite3_finalize(sqlite3_stmt *);
extern int sqlite3_create_function(sqlite3 *, const char *, int, int, void *, void *, void *, void *);
extern int sqlite3_value_int(void *);
extern void sqlite3_result_int(void *, int);
extern unsigned long crc32(unsigned long, const void *, unsigned), compressBound(unsigned long);
extern int compress(void *, unsigned long *, const void *, unsigned long);
extern int uncompress(void *, unsigned long *, const void *, unsigned long);
extern void *gzopen(const char *, const char *);
extern int gzwrite(void *, const void *, unsigned), gzread(void *, void *, unsigned), gzclose(void *);
extern int BZ2_bzBuffToBuffCompress(char *, unsigned *, char *, unsigned, int, int, int);
extern int BZ2_bzBuffToBuffDecompress(char *, unsigned *, char *, unsigned, int, int);
extern int pthread_create(void **, void *, void *(*)(void *), void *), pthread_join(void *, void **);

static int row(void *label, int n, char **v, char **names) {
    printf("%s", (char *)label);
    for (int i = 0; i < n; i++) printf(" %s=%s", names[i], v[i] ? v[i] : "NULL");
    printf("\n");
    return 0;
}
static int run(sqlite3 *db, const char *label, const char *sql) {
    int r = sqlite3_exec(db, sql, row, (void *)label, 0);
    if (r) printf("%s: error %d %s\n", label, r, sqlite3_errmsg(db));
    return r;
}
static void twice(void *ctx, int n, void **args) { sqlite3_result_int(ctx, 2 * sqlite3_value_int(args[0])); }

static const char *path;
static void *worker(void *id) {
    sqlite3 *db;
    sqlite3_open(path, &db);
    sqlite3_exec(db, "PRAGMA busy_timeout=20000", 0, 0, 0);
    for (int i = 0; i < 10; i++)
        if (sqlite3_exec(db, "BEGIN IMMEDIATE; UPDATE counter SET n = n + 1; COMMIT", 0, 0, 0))
            printf("worker: %s\n", sqlite3_errmsg(db));
    sqlite3_close(db);
    return 0;
}

int main(int argc, char **argv) {
    sqlite3 *db, *other;
    sqlite3_stmt *st;
    char name[1024];
    path = argv[1];
    if (argc > 3) {                                   /* only: may this be written? */
        printf("open %d\n", sqlite3_open(path, &db));
        run(db, "write", "UPDATE counter SET n = 1000");
        return 0;
    }
    printf("open %d version 3: %d\n", sqlite3_open(path, &db), sqlite3_libversion()[0] == '3');
    run(db, "create", "CREATE TABLE t(id INTEGER PRIMARY KEY, name TEXT, v REAL); CREATE TABLE counter(n INTEGER);"
                      "INSERT INTO counter VALUES(0)");
    run(db, "begin", "BEGIN");
    sqlite3_prepare_v2(db, "INSERT INTO t(name, v) VALUES(?, ? / 4.0)", -1, &st, 0);
    for (int i = 0; i < 500; i++) {
        snprintf(name, sizeof name, "item %d", i);
        sqlite3_bind_text(st, 1, name, -1, (void *)-1);
        sqlite3_bind_int(st, 2, i);
        if (sqlite3_step(st) != 101) printf("step: %s\n", sqlite3_errmsg(db));
        sqlite3_reset(st);
    }
    sqlite3_finalize(st);
    run(db, "commit", "COMMIT");
    sqlite3_create_function(db, "twice", 1, 1, 0, twice, 0, 0);
    run(db, "sum", "SELECT count(*) c, sum(v) s, twice(max(id)) m FROM t");
    run(db, "rollback", "BEGIN; DELETE FROM t; ROLLBACK; SELECT count(*) c FROM t");
    run(db, "fts", "CREATE VIRTUAL TABLE f USING fts5(body); INSERT INTO f VALUES('the quick fox'), ('lazy dogs');"
                   "SELECT body FROM f WHERE f MATCH 'quick'");
    run(db, "json", "SELECT json_extract('{\"a\":[1,2,3]}', '$.a[1]') j, round(sqrt(2), 3) q, date('2024-02-29', '+1 year') d");
    run(db, "bad", "SELECT x FROM nowhere");
    sqlite3_open(path, &other);
    run(db, "lock", "BEGIN IMMEDIATE");
    run(other, "other", "BEGIN IMMEDIATE");
    run(db, "unlock", "COMMIT");
    run(other, "wal", "PRAGMA journal_mode=WAL");
    run(db, "wal write", "BEGIN; INSERT INTO t(name) VALUES('new')");
    run(other, "wal reader", "SELECT count(*) c FROM t");        /* readers go on while somebody writes */
    run(db, "wal commit", "COMMIT");
    run(other, "wal reader", "SELECT count(*) c FROM t");
    void *t[3];
    for (int i = 0; i < 3; i++) pthread_create(&t[i], 0, worker, 0);
    for (int i = 0; i < 3; i++) pthread_join(t[i], 0);
    run(db, "threads", "SELECT n FROM counter");
    printf("close %d", sqlite3_close(other));
    run(db, "", "PRAGMA journal_mode=DELETE");
    run(db, "check", "PRAGMA integrity_check");
    printf("close %d\n", sqlite3_close(db));

    enum { N = 200000 };
    unsigned char *data = malloc(N), *packed = malloc(2 * N), *back = malloc(N);
    unsigned x = 1;
    for (int i = 0; i < N; i++) data[i] = i % 7 ? "abcdefgh"[i % 8] : (x = x * 1103515245 + 12345) >> 24;
    unsigned long size = compressBound(N), len = N;
    int r = compress(packed, &size, data, N);
    printf("zlib %d smaller %d", r, size < N / 2);
    r = uncompress(back, &len, packed, size);
    printf(" back %d %d, crc %08lx\n", r, len == N && !memcmp(data, back, N), crc32(0, "123456789", 9));
    snprintf(name, sizeof name, "%s/x.gz", argv[2]);
    void *gz = gzopen(name, "wb9");
    printf("gzip %d", gzwrite(gz, data, N));
    printf(" %d", gzclose(gz));
    gz = gzopen(name, "rb");
    memset(back, 0, N);
    printf(" %d %d\n", gzread(gz, back, N), !memcmp(data, back, N));
    gzclose(gz);
    unsigned n = 2 * N, m = N;
    r = BZ2_bzBuffToBuffCompress((char *)packed, &n, (char *)data, N, 9, 0, 0);
    printf("bzip2 %d smaller %d", r, n < N / 2);
    memset(back, 0, N);
    r = BZ2_bzBuffToBuffDecompress((char *)back, &m, (char *)packed, n, 0, 0);
    printf(" back %d %d\n", r, m == N && !memcmp(data, back, N));
    snprintf(name, sizeof name, "%s/x.bz2", argv[2]);
    FILE *f = fopen(name, "wb");
    fwrite(packed, 1, n, f);
    fclose(f);
    return 0;
}

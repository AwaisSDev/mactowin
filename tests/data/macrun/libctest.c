/* Exercises libSystem the way macOS programs call it (Darwin layouts, flags and ABI).
 * Prints one "ok"/"FAIL" line per check and exits with the number of failures. */
typedef unsigned long size_t;
typedef long ssize_t;
typedef int wchar_t;
typedef long long off_t;
typedef long time_t;
typedef __builtin_va_list va_list;

int printf(const char *, ...);
int snprintf(char *, size_t, const char *, ...);
int sscanf(const char *, const char *, ...);
int strcmp(const char *, const char *);
size_t strlen(const char *);
void *memmem(const void *, size_t, const void *, size_t);
char *strcasestr(const char *, const char *);
char *strsep(char **, const char *);
double strtod(const char *, char **);
void *malloc(size_t);
void free(void *);
void qsort_r(void *, size_t, size_t, void *, int (*)(void *, const void *, const void *));

/* Darwin <regex.h> */
typedef struct { int re_magic; size_t re_nsub; const char *re_endp; void *re_g; } regex_t;
typedef struct { off_t rm_so, rm_eo; } regmatch_t;
int regcomp(regex_t *, const char *, int);
int regexec(const regex_t *, const char *, size_t, regmatch_t *, int);
void regfree(regex_t *);
#define REG_EXTENDED 1
#define REG_ICASE 2
#define REG_STARTEND 4

/* Darwin <getopt.h> */
struct option { const char *name; int has_arg; int *flag; int val; };
int getopt_long(int, char *const *, const char *, const struct option *, int *);
extern char *optarg;
extern int optind;

/* Darwin <setjmp.h> */
typedef int jmp_buf[48];
int setjmp(jmp_buf);
void longjmp(jmp_buf, int);

/* time */
struct tm { int tm_sec, tm_min, tm_hour, tm_mday, tm_mon, tm_year, tm_wday, tm_yday, tm_isdst; long tm_gmtoff; char *tm_zone; };
char *strptime(const char *, const char *, struct tm *);
size_t strftime(char *, size_t, const char *, const struct tm *);
time_t timegm(struct tm *);
struct tm *gmtime_r(const time_t *, struct tm *);

/* wide characters and conversion */
size_t mbstowcs(wchar_t *, const char *, size_t);
size_t wcstombs(char *, const wchar_t *, size_t);
int wcwidth(wchar_t);
int iswalpha(int);
int towupper(int);
typedef void *iconv_t;
iconv_t iconv_open(const char *, const char *);
size_t iconv(iconv_t, char **, size_t *, char **, size_t *);
int iconv_close(iconv_t);
char *setlocale(int, const char *);

/* Darwin <fnmatch.h> */
int fnmatch(const char *, const char *, int);
#define FNM_NOESCAPE 0x01
#define FNM_PATHNAME 0x02

static int failures;
static void check(const char *name, int ok)
{
    printf("%s %s\n", ok ? "ok  " : "FAIL", name);
    if (!ok) failures++;
}

static int by_key(void *thunk, const void *a, const void *b)
{
    int dir = *(int *)thunk;
    return dir * (*(const int *)a - *(const int *)b);
}

static jmp_buf jb;
static void jump_back(int v) { longjmp(jb, v); }

int main(int argc, char **argv)
{
    char buf[256];

    /* regex with Darwin's struct layout, flags and REG_STARTEND */
    regex_t re;
    regmatch_t m[3];
    int rc = regcomp(&re, "([a-z]+)-([0-9]+)", REG_EXTENDED | REG_ICASE);
    check("regcomp", rc == 0 && re.re_nsub == 2);
    rc = regexec(&re, "id: ABC-123;", 3, m, 0);
    check("regexec groups", rc == 0 && m[1].rm_so == 4 && m[1].rm_eo == 7 && m[2].rm_so == 8 && m[2].rm_eo == 11);
    m[0].rm_so = 3; m[0].rm_eo = 12;
    rc = regexec(&re, "xx xyz-9 tail", 3, m, REG_STARTEND);
    check("regexec REG_STARTEND", rc == 0 && m[0].rm_so == 3 && m[0].rm_eo == 8);
    regfree(&re);

    /* BSD qsort_r: the thunk comes first */
    int v[] = {5, 1, 4, 2, 3}, dir = -1;
    qsort_r(v, 5, sizeof v[0], &dir, by_key);
    check("qsort_r (BSD order)", v[0] == 5 && v[4] == 1);

    /* getopt_long permutes non-options to the end, as on macOS */
    static struct option opts[] = {{"name", 1, 0, 'n'}, {"verbose", 0, 0, 'v'}, {0, 0, 0, 0}};
    char *av[] = {"prog", "file1", "--name=x", "file2", "-v", "--", "-z", 0};
    int c, seen_n = 0, seen_v = 0;
    optind = 1;
    while ((c = getopt_long(7, av, "n:v", opts, 0)) != -1) {
        if (c == 'n' && !strcmp(optarg, "x")) seen_n = 1;
        if (c == 'v') seen_v = 1;
    }
    check("getopt_long", seen_n && seen_v && optind == 4 && !strcmp(av[4], "file1") && !strcmp(av[6], "-z"));

    /* setjmp/longjmp */
    volatile int rounds = 0;
    int r = setjmp(jb);
    if (r < 3) { rounds++; jump_back(r + 1); }
    check("setjmp/longjmp", r == 3 && rounds == 3);

    /* time conversion */
    struct tm tm = {0};
    char *end = strptime("2024-02-29 13:45:07", "%Y-%m-%d %H:%M:%S", &tm);
    time_t t = timegm(&tm);
    check("strptime + timegm", end && *end == 0 && t == 1709214307);
    struct tm g;
    gmtime_r(&t, &g);
    strftime(buf, sizeof buf, "%A %d %B %Y, %j", &g);
    check("strftime", !strcmp(buf, "Thursday 29 February 2024, 060"));

    /* UTF-8, wide characters, iconv */
    setlocale(6, "");
    wchar_t w[16];
    size_t n = mbstowcs(w, "h\xc3\xa9\xe6\xbc\xa2!", 16);
    check("mbstowcs UTF-8", n == 4 && w[1] == 0xe9 && w[2] == 0x6f22);
    check("wcwidth", wcwidth(0x6f22) == 2 && wcwidth('a') == 1);
    check("iswalpha/towupper", iswalpha(0xe9) && towupper(0xe9) == 0xc9);
    iconv_t cd = iconv_open("UTF-8", "ISO-8859-1");
    char in[] = "caf\xe9", *ip = in, *op = buf;
    size_t il = 4, ol = sizeof buf;
    size_t ir = iconv(cd, &ip, &il, &op, &ol);
    *op = 0;
    check("iconv latin1 -> utf8", ir != (size_t)-1 && !strcmp(buf, "caf\xc3\xa9"));
    iconv_close(cd);

    /* fnmatch with Darwin's flag values */
    check("fnmatch", fnmatch("*.c", "dir/a.c", 0) == 0 && fnmatch("*.c", "dir/a.c", FNM_PATHNAME) != 0 &&
                     fnmatch("[[:digit:]]?", "7x", 0) == 0);

    /* strings and numbers */
    check("memmem/strcasestr", memmem("abcdef", 6, "cd", 2) && strcasestr("Hello World", "WORLD"));
    char line[] = "a,b,,c", *p = line, *tok;
    int count = 0;
    while ((tok = strsep(&p, ",")) != 0) count++;
    check("strsep", count == 4);
    int a; double d; char word[16];
    check("sscanf", sscanf("42 3.5e2 word", "%d %lf %15s", &a, &d, word) == 3 && a == 42 && d == 350.0 &&
                    !strcmp(word, "word"));
    snprintf(buf, sizeof buf, "%.3g|%a|%'d|%08.3f|%-5s|%lld", 0.000123456, 1.0, 1234, 3.14159, "ab", -9000000000LL);
    check("snprintf", !strcmp(buf, "0.000123|0x1p+0|1234|0003.142|ab   |-9000000000"));
    check("strtod", strtod("0x1.8p1", 0) == 3.0 && strtod("1e-320", 0) > 0);

    printf("%d failure(s)\n", failures);
    return failures;
}

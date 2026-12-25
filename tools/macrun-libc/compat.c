/* Darwin entry points on top of musl, for maclayer's emulated libSystem.
 *
 * musl supplies portable C library code; this file adapts it to what macOS programs expect:
 * Darwin-only functions (_chk variants, xlocale _l variants, __sincos_stret...), Darwin struct
 * layouts (regex_t) and flag values (regcomp, fnmatch), and the BSD argument order of qsort_r.
 * Operating-system services (files, memory, errno) come from maclayer's Python layer, which this
 * library imports like any macOS program imports libSystem.
 */
#include <stddef.h>
#include <stdint.h>
#include <stdarg.h>
#include <string.h>
/* musl declares the GNU qsort_r; macOS programs use the BSD one defined below */
#define qsort_r __musl_qsort_r_gnu
#include <stdlib.h>
#undef qsort_r
#include <stdio.h>
#include <wchar.h>
/* Darwin's wctrans_t is an int; keep musl's pointer-typed declarations out of the way */
#define wctrans __musl_wctrans
#define towctrans __musl_towctrans
#include <wctype.h>
#undef wctrans
#undef towctrans
#include <ctype.h>
#include <math.h>
#include <time.h>
#include <locale.h>

#define EXPORT __attribute__((visibility("default")))
#define HIDDEN __attribute__((visibility("hidden")))

/* ------------------------------------------------------------------ services from the Python layer */
extern int *__error(void);
extern int open(const char *, int, ...);
extern int close(int);
extern int fstat(int, void *);  /* Darwin struct stat: st_size at offset 96 */
extern void *mmap(void *, size_t, int, int, int, long);
extern int munmap(void *, size_t);
extern void abort(void);

HIDDEN int *__errno_location(void) { return __error(); }
HIDDEN int *___errno_location(void) { return __error(); }

/* musl's internal allocator names and weak hooks whose defaults are static functions */
HIDDEN void *__libc_malloc(size_t n) { return malloc(n); }
HIDDEN void *__libc_calloc(size_t n, size_t m) { return calloc(n, m); }
HIDDEN void __libc_free(void *p) { free(p); }


/* musl's thread pointer: one static thread descriptor (locale, errno slot unused). */
#include "pthread_impl.h"
#include "locale_impl.h"
static struct pthread maclayer_self = { .self = &maclayer_self, .locale = (locale_t)&__c_dot_utf8_locale };
HIDDEN uintptr_t __maclayer_tp = (uintptr_t)&maclayer_self + sizeof(struct pthread);

/* time zone files, read through the Python layer instead of Linux system calls */
HIDDEN const unsigned char *__map_file(const char *path, size_t *size)
{
    unsigned char st[256];
    int fd = open(path, 0);
    if (fd < 0) return 0;
    if (fstat(fd, st)) { close(fd); return 0; }
    long long n = *(long long *)(st + 96);
    void *p = n > 0 ? mmap(0, (size_t)n, 1 /* PROT_READ */, 2 /* MAP_PRIVATE */, fd, 0) : (void *)-1;
    close(fd);
    if (p == (void *)-1) return 0;
    *size = (size_t)n;
    return p;
}

HIDDEN int __munmap(void *p, size_t n) { return munmap(p, n); }

/* ------------------------------------------------------------------ fortified (_chk) variants */
static void chk_fail(void)
{
    static const char msg[] = "detected buffer overflow\n";
    extern long write(int, const void *, size_t);
    write(2, msg, sizeof msg - 1);
    abort();
}

#define CHK(cond) do { if (cond) chk_fail(); } while (0)

EXPORT void *__memcpy_chk(void *d, const void *s, size_t n, size_t dn) { CHK(n > dn); return memcpy(d, s, n); }
EXPORT void *__memmove_chk(void *d, const void *s, size_t n, size_t dn) { CHK(n > dn); return memmove(d, s, n); }
EXPORT void *__memset_chk(void *d, int c, size_t n, size_t dn) { CHK(n > dn); return memset(d, c, n); }
EXPORT void *__memccpy_chk(void *d, const void *s, int c, size_t n, size_t dn) { CHK(n > dn); return memccpy(d, s, c, n); }
EXPORT char *__strcpy_chk(char *d, const char *s, size_t dn) { CHK(strlen(s) >= dn); return strcpy(d, s); }
EXPORT char *__stpcpy_chk(char *d, const char *s, size_t dn) { CHK(strlen(s) >= dn); return stpcpy(d, s); }
EXPORT char *__strncpy_chk(char *d, const char *s, size_t n, size_t dn) { CHK(n > dn); return strncpy(d, s, n); }
EXPORT char *__stpncpy_chk(char *d, const char *s, size_t n, size_t dn) { CHK(n > dn); return stpncpy(d, s, n); }
EXPORT char *__strcat_chk(char *d, const char *s, size_t dn) { CHK(strlen(d) + strlen(s) >= dn); return strcat(d, s); }
EXPORT char *__strncat_chk(char *d, const char *s, size_t n, size_t dn)
{
    size_t sl = strnlen(s, n);
    CHK(strlen(d) + sl >= dn);
    return strncat(d, s, n);
}
EXPORT size_t __strlcpy_chk(char *d, const char *s, size_t n, size_t dn) { CHK(n > dn); return strlcpy(d, s, n); }
EXPORT size_t __strlcat_chk(char *d, const char *s, size_t n, size_t dn) { CHK(n > dn); return strlcat(d, s, n); }
EXPORT int __vsnprintf_chk(char *s, size_t n, int fl, size_t sn, const char *f, va_list ap)
{
    (void)fl; CHK(n > sn); return vsnprintf(s, n, f, ap);
}
EXPORT int __snprintf_chk(char *s, size_t n, int fl, size_t sn, const char *f, ...)
{
    va_list ap; va_start(ap, f); int r = __vsnprintf_chk(s, n, fl, sn, f, ap); va_end(ap); return r;
}
EXPORT int __vsprintf_chk(char *s, int fl, size_t sn, const char *f, va_list ap)
{
    (void)fl;
    int r = vsnprintf(s, sn, f, ap);
    CHK(r >= 0 && (size_t)r >= sn);
    return r;
}
EXPORT int __sprintf_chk(char *s, int fl, size_t sn, const char *f, ...)
{
    va_list ap; va_start(ap, f); int r = __vsprintf_chk(s, fl, sn, f, ap); va_end(ap); return r;
}

/* ------------------------------------------------------------------ xlocale (_l) variants: one locale */
EXPORT int vsnprintf_l(char *s, size_t n, locale_t l, const char *f, va_list ap) { (void)l; return vsnprintf(s, n, f, ap); }
EXPORT int snprintf_l(char *s, size_t n, locale_t l, const char *f, ...)
{
    va_list ap; va_start(ap, f); int r = vsnprintf(s, n, f, ap); va_end(ap); (void)l; return r;
}
EXPORT int sprintf_l(char *s, locale_t l, const char *f, ...)
{
    va_list ap; va_start(ap, f); int r = vsprintf(s, f, ap); va_end(ap); (void)l; return r;
}
EXPORT int vasprintf_l(char **s, locale_t l, const char *f, va_list ap) { (void)l; return vasprintf(s, f, ap); }
EXPORT int asprintf_l(char **s, locale_t l, const char *f, ...)
{
    va_list ap; va_start(ap, f); int r = vasprintf(s, f, ap); va_end(ap); (void)l; return r;
}
EXPORT int vsscanf_l(const char *s, locale_t l, const char *f, va_list ap) { (void)l; return vsscanf(s, f, ap); }
EXPORT int sscanf_l(const char *s, locale_t l, const char *f, ...)
{
    va_list ap; va_start(ap, f); int r = vsscanf(s, f, ap); va_end(ap); (void)l; return r;
}
EXPORT long strtol_l(const char *s, char **e, int b, locale_t l) { (void)l; return strtol(s, e, b); }
EXPORT long long strtoll_l(const char *s, char **e, int b, locale_t l) { (void)l; return strtoll(s, e, b); }
EXPORT unsigned long strtoul_l(const char *s, char **e, int b, locale_t l) { (void)l; return strtoul(s, e, b); }
EXPORT unsigned long long strtoull_l(const char *s, char **e, int b, locale_t l) { (void)l; return strtoull(s, e, b); }
EXPORT double atof_l(const char *s, locale_t l) { (void)l; return atof(s); }
EXPORT int mbtowc_l(wchar_t *w, const char *s, size_t n, locale_t l) { (void)l; return mbtowc(w, s, n); }
EXPORT size_t mbrtowc_l(wchar_t *w, const char *s, size_t n, mbstate_t *st, locale_t l) { (void)l; return mbrtowc(w, s, n, st); }
EXPORT size_t wcrtomb_l(char *s, wchar_t w, mbstate_t *st, locale_t l) { (void)l; return wcrtomb(s, w, st); }
EXPORT int wcwidth_l(wchar_t w, locale_t l) { (void)l; return wcwidth(w); }
EXPORT int ___mb_cur_max_l(locale_t l) { (void)l; return 4; }
EXPORT int ___mb_cur_max(void) { return 4; }   /* (__mb_cur_max is a variable: see _setup_data in libsystem.py) */

/* ------------------------------------------------------------------ Darwin <ctype.h> internals */
EXPORT int __tolower(int c) { return c < 0 ? c : (int)towlower((wint_t)c); }
EXPORT int __toupper(int c) { return c < 0 ? c : (int)towupper((wint_t)c); }
EXPORT int __wcwidth(int c) { return wcwidth((wchar_t)c); }

/* Darwin rune-type masks */
#define CT_A 0x100L
#define CT_C 0x200L
#define CT_D 0x400L
#define CT_G 0x800L
#define CT_L 0x1000L
#define CT_P 0x2000L
#define CT_S 0x4000L
#define CT_U 0x8000L
#define CT_X 0x10000L
#define CT_B 0x20000L
#define CT_R 0x40000L
#define CT_SW_MASK 0xe0000000L
#define CT_SW0 0x20000000L
#define CT_SW1 0x40000000L
#define CT_SW2 0x80000000L

static unsigned long runetype(int c)
{
    if (c < 0) return 0;
    wint_t w = (wint_t)c;
    unsigned long m = 0;
    if (iswalpha(w)) m |= CT_A | CT_R | CT_G;
    if (iswdigit(w)) m |= CT_D | CT_R | CT_G | CT_X;
    if (iswxdigit(w)) m |= CT_X;
    if (iswlower(w)) m |= CT_L;
    if (iswupper(w)) m |= CT_U;
    if (iswspace(w)) m |= CT_S;
    if (iswblank(w)) m |= CT_B;
    if (iswcntrl(w)) m |= CT_C;
    if (iswpunct(w)) m |= CT_P | CT_G | CT_R;
    if (iswprint(w)) m |= CT_R;
    if (iswgraph(w)) m |= CT_G;
    if (c >= 0x80 && iswprint(w)) {
        int width = wcwidth((wchar_t)c);
        m |= width == 0 ? 0 : width == 2 ? CT_SW2 : CT_SW1;
    }
    return m;
}

EXPORT unsigned long __maskrune(int c, unsigned long mask) { return runetype(c) & mask; }
EXPORT unsigned long __maskrune_l(int c, unsigned long mask, locale_t l) { (void)l; return runetype(c) & mask; }
EXPORT int __istype(int c, unsigned long mask) { return !!(runetype(c) & mask); }
EXPORT int __istype_l(int c, unsigned long mask, locale_t l) { (void)l; return !!(runetype(c) & mask); }
EXPORT int __isctype(int c, unsigned long mask) { return !!(runetype(c) & mask); }
EXPORT unsigned long __runetype(int c) { return runetype(c); }

/* wctrans_t is an int on Darwin (a pointer in musl) */
EXPORT int wctrans(const char *name)
{
    if (!strcmp(name, "tolower")) return 1;
    if (!strcmp(name, "toupper")) return 2;
    return 0;
}
EXPORT wint_t towctrans(wint_t c, int t) { return t == 1 ? towlower(c) : t == 2 ? towupper(c) : c; }

/* ------------------------------------------------------------------ Darwin <math.h> internals */
struct dpair { double a, b; };
struct fpair { float a, b; };
EXPORT struct dpair __sincos_stret(double x) { struct dpair r = { sin(x), cos(x) }; return r; }
EXPORT struct fpair __sincosf_stret(float x) { struct fpair r = { sinf(x), cosf(x) }; return r; }
static double sinpi_(double x) { double r = fmod(x, 2.0); return r == 1.0 || r == 0.0 || r == -1.0 ? 0.0 : sin(M_PI * r); }
static double cospi_(double x) { double r = fmod(fabs(x), 2.0); return r == 0.5 || r == 1.5 ? 0.0 : cos(M_PI * r); }
EXPORT double __sinpi(double x) { return sinpi_(x); }
EXPORT double __cospi(double x) { return cospi_(x); }
EXPORT double __tanpi(double x) { return sinpi_(x) / cospi_(x); }
EXPORT float __sinpif(float x) { return (float)sinpi_(x); }
EXPORT float __cospif(float x) { return (float)cospi_(x); }
EXPORT struct dpair __sincospi_stret(double x) { struct dpair r = { sinpi_(x), cospi_(x) }; return r; }
EXPORT struct fpair __sincospif_stret(float x) { struct fpair r = { (float)sinpi_(x), (float)cospi_(x) }; return r; }
EXPORT double __exp10(double x) { return exp10(x); }
EXPORT float __exp10f(float x) { return exp10f(x); }
/* Darwin: FP_NAN 1, FP_INFINITE 2, FP_ZERO 3, FP_NORMAL 4, FP_SUBNORMAL 5 (builtins: no recursion into musl) */
#define DCLASS(x) __builtin_fpclassify(1, 2, 4, 5, 3, (x))
EXPORT int __fpclassifyd(double x) { return DCLASS(x); }
EXPORT int __fpclassifyf(float x) { return DCLASS(x); }
EXPORT int __fpclassify(double x) { return DCLASS(x); }
EXPORT int __fpclassifyl(long double x) { return DCLASS(x); }
EXPORT int __isnand(double x) { return __builtin_isnan(x); }
EXPORT int __isnanf(float x) { return __builtin_isnan(x); }
EXPORT int __isinfd(double x) { return __builtin_isinf(x); }
EXPORT int __isinff(float x) { return __builtin_isinf(x); }
EXPORT int __isfinited(double x) { return __builtin_isfinite(x); }
EXPORT int __isfinitef(float x) { return __builtin_isfinite(x); }
EXPORT int __isnormald(double x) { return __builtin_isnormal(x); }
EXPORT int __isnormalf(float x) { return __builtin_isnormal(x); }
EXPORT int __signbitd(double x) { return __builtin_signbit(x); }
EXPORT int __signbitf(float x) { return __builtin_signbit(x); }
EXPORT int __signbit(double x) { return __builtin_signbit(x); }

/* complex multiplication helpers the compiler emits (from compiler-rt's algorithm) */
#define CRT_INF __builtin_inf()
static double copysign_(double a, double b) { return __builtin_copysign(a, b); }
EXPORT double _Complex __muldc3(double a, double b, double c, double d)
{
    double ac = a * c, bd = b * d, ad = a * d, bc = b * c;
    double re = ac - bd, im = ad + bc;
    if (__builtin_isnan(re) && __builtin_isnan(im)) {
        int recalc = 0;
        if (__builtin_isinf(a) || __builtin_isinf(b)) {
            a = copysign_(__builtin_isinf(a) ? 1 : 0, a); b = copysign_(__builtin_isinf(b) ? 1 : 0, b);
            if (__builtin_isnan(c)) c = copysign_(0, c);
            if (__builtin_isnan(d)) d = copysign_(0, d);
            recalc = 1;
        }
        if (__builtin_isinf(c) || __builtin_isinf(d)) {
            c = copysign_(__builtin_isinf(c) ? 1 : 0, c); d = copysign_(__builtin_isinf(d) ? 1 : 0, d);
            if (__builtin_isnan(a)) a = copysign_(0, a);
            if (__builtin_isnan(b)) b = copysign_(0, b);
            recalc = 1;
        }
        if (!recalc && (__builtin_isinf(ac) || __builtin_isinf(bd) || __builtin_isinf(ad) || __builtin_isinf(bc))) {
            if (__builtin_isnan(a)) a = copysign_(0, a);
            if (__builtin_isnan(b)) b = copysign_(0, b);
            if (__builtin_isnan(c)) c = copysign_(0, c);
            if (__builtin_isnan(d)) d = copysign_(0, d);
            recalc = 1;
        }
        if (recalc) { re = CRT_INF * (a * c - b * d); im = CRT_INF * (a * d + b * c); }
    }
    double _Complex z;
    __real__ z = re;
    __imag__ z = im;
    return z;
}
EXPORT float _Complex __mulsc3(float a, float b, float c, float d)
{
    double _Complex z = __muldc3(a, b, c, d);
    float _Complex r;
    __real__ r = (float)__real__ z;
    __imag__ r = (float)__imag__ z;
    return r;
}

/* ------------------------------------------------------------------ BSD sorting */
HIDDEN void __qsort_r(void *, size_t, size_t, int (*)(const void *, const void *, void *), void *);

struct thunk { void *arg; int (*cmp)(void *, const void *, const void *); };
static int bsd_cmp(const void *a, const void *b, void *t)
{
    struct thunk *th = t;
    return th->cmp(th->arg, a, b);
}
/* BSD order: qsort_r(base, n, size, thunk, compar(thunk, a, b)) */
EXPORT void qsort_r(void *base, size_t n, size_t sz, void *arg, int (*cmp)(void *, const void *, const void *))
{
    struct thunk th = { arg, cmp };
    __qsort_r(base, n, sz, bsd_cmp, &th);
}
EXPORT int heapsort(void *base, size_t n, size_t sz, int (*cmp)(const void *, const void *))
{
    qsort(base, n, sz, cmp);
    return 0;
}
EXPORT int mergesort(void *base, size_t n, size_t sz, int (*cmp)(const void *, const void *))
{
    /* stable: insertion sort into a scratch copy for small inputs, else a top-down merge */
    char *tmp = malloc(n * sz);
    if (!tmp && n) return -1;
    char *a = base;
    for (size_t width = 1; width < n; width *= 2) {
        for (size_t lo = 0; lo < n; lo += 2 * width) {
            size_t mid = lo + width < n ? lo + width : n, hi = lo + 2 * width < n ? lo + 2 * width : n;
            size_t i = lo, j = mid, k = lo;
            while (i < mid && j < hi) {
                if (cmp(a + i * sz, a + j * sz) <= 0) memcpy(tmp + k++ * sz, a + i++ * sz, sz);
                else memcpy(tmp + k++ * sz, a + j++ * sz, sz);
            }
            while (i < mid) memcpy(tmp + k++ * sz, a + i++ * sz, sz);
            while (j < hi) memcpy(tmp + k++ * sz, a + j++ * sz, sz);
        }
        memcpy(a, tmp, n * sz);
    }
    free(tmp);
    return 0;
}

/* ------------------------------------------------------------------ regex.h with Darwin's layout and flags */
#define regcomp __musl_regcomp
#define regexec __musl_regexec
#define regfree __musl_regfree
#define regerror __musl_regerror
#include <regex.h>  /* musl's; the build compiles musl's regex code under these __musl_* names */
#undef regcomp
#undef regexec
#undef regfree
#undef regerror

typedef struct { int re_magic; size_t re_nsub; const char *re_endp; void *re_g; } darwin_regex_t;
#define D_REG_EXTENDED 0001
#define D_REG_ICASE 0002
#define D_REG_NOSUB 0004
#define D_REG_NEWLINE 0010
#define D_REG_NOSPEC 0020
#define D_REG_PEND 0040
#define D_REG_NOTBOL 00001
#define D_REG_NOTEOL 00002
#define D_REG_STARTEND 00004
#define D_MAGIC 0x6d74776e

EXPORT int regcomp(darwin_regex_t *dre, const char *pattern, int cflags)
{
    size_t len = (cflags & D_REG_PEND) && dre->re_endp ? (size_t)(dre->re_endp - pattern) : strlen(pattern);
    char *pat;
    if (cflags & D_REG_NOSPEC) {
        pat = malloc(2 * len + 1);
        if (!pat) return REG_ESPACE;
        size_t k = 0;
        for (size_t i = 0; i < len; i++) {
            if (strchr("\\^$.[]|()?*+{}", pattern[i])) pat[k++] = '\\';
            pat[k++] = pattern[i];
        }
        pat[k] = 0;
        cflags |= D_REG_EXTENDED;
    } else {
        pat = malloc(len + 1);
        if (!pat) return REG_ESPACE;
        memcpy(pat, pattern, len);
        pat[len] = 0;
    }
    int flags = (cflags & D_REG_EXTENDED ? REG_EXTENDED : 0) | (cflags & D_REG_ICASE ? REG_ICASE : 0) |
                (cflags & D_REG_NOSUB ? REG_NOSUB : 0) | (cflags & D_REG_NEWLINE ? REG_NEWLINE : 0);
    regex_t *re = malloc(sizeof *re);
    if (!re) { free(pat); return REG_ESPACE; }
    int r = __musl_regcomp(re, pat, flags);
    free(pat);
    if (r) { free(re); return r; }
    dre->re_magic = D_MAGIC;
    dre->re_nsub = re->re_nsub;
    dre->re_g = re;
    return 0;
}

EXPORT int regexec(const darwin_regex_t *dre, const char *s, size_t nmatch, regmatch_t *pm, int eflags)
{
    if (dre->re_magic != D_MAGIC) return REG_BADPAT;
    regex_t *re = dre->re_g;
    int flags = (eflags & D_REG_NOTBOL ? REG_NOTBOL : 0) | (eflags & D_REG_NOTEOL ? REG_NOTEOL : 0);
    if (!(eflags & D_REG_STARTEND))
        return __musl_regexec(re, s, nmatch, pm, flags);
    regoff_t so = pm[0].rm_so, eo = pm[0].rm_eo;
    char *sub = malloc((size_t)(eo - so) + 1);
    if (!sub) return REG_ESPACE;
    memcpy(sub, s + so, (size_t)(eo - so));
    sub[eo - so] = 0;
    int r = __musl_regexec(re, sub, nmatch, pm, flags);
    free(sub);
    if (!r)
        for (size_t i = 0; i < nmatch; i++)
            if (pm[i].rm_so >= 0) { pm[i].rm_so += so; pm[i].rm_eo += so; }
    return r;
}

EXPORT void regfree(darwin_regex_t *dre)
{
    if (dre->re_magic == D_MAGIC && dre->re_g) {
        __musl_regfree(dre->re_g);
        free(dre->re_g);
    }
    dre->re_magic = 0;
    dre->re_g = 0;
}

EXPORT size_t regerror(int code, const darwin_regex_t *dre, char *buf, size_t size)
{
    (void)dre;
    return __musl_regerror(code, 0, buf, size);
}

/* fnmatch: Darwin swaps the values of FNM_NOESCAPE and FNM_PATHNAME */
#define fnmatch __musl_fnmatch
#include <fnmatch.h>
#undef fnmatch
EXPORT int fnmatch(const char *pat, const char *s, int dflags)
{
    int flags = (dflags & 1 ? FNM_NOESCAPE : 0) | (dflags & 2 ? FNM_PATHNAME : 0) |
                (dflags & 4 ? FNM_PERIOD : 0) | (dflags & 8 ? FNM_LEADING_DIR : 0) |
                (dflags & 16 ? FNM_CASEFOLD : 0);
    return __musl_fnmatch(pat, s, flags);
}

#ifdef __x86_64__
/* The floating-point environment: macOS on Intel numbers its flags and rounding modes as the processor does. */
#include <fenv.h>
static unsigned get_mxcsr(void) { unsigned v; __asm__("stmxcsr %0" : "=m"(v)); return v; }
static void set_mxcsr(unsigned v) { __asm__("ldmxcsr %0" : : "m"(v)); }
static unsigned short x87_control(void) { unsigned short v; __asm__("fnstcw %0" : "=m"(v)); return v; }
static unsigned short x87_status(void) { unsigned short v; __asm__("fnstsw %0" : "=m"(v)); return v; }

EXPORT void __bzero(void *p, size_t n) { memset(p, 0, n); }          /* what clang calls there to clear memory */

EXPORT int fegetround(void) { return x87_control() & 0xC00; }
EXPORT int fesetround(int r)
{
    if (r & ~0xC00) return -1;
    unsigned short c = (x87_control() & ~0xC00) | r;
    __asm__("fldcw %0" : : "m"(c));
    set_mxcsr((get_mxcsr() & ~0x6000) | r << 3);
    return 0;
}
EXPORT int fetestexcept(int e) { return (get_mxcsr() | x87_status()) & e & 0x3F; }
EXPORT int feclearexcept(int e)
{
    unsigned left = (get_mxcsr() | x87_status()) & 0x3F & ~e;
    __asm__("fnclex");                                   /* what stays is kept in the SSE flags */
    set_mxcsr((get_mxcsr() & ~0x3F) | left);
    return 0;
}
EXPORT int feraiseexcept(int e) { set_mxcsr(get_mxcsr() | (e & 0x3F)); return 0; }

/* (a+bi)(c+di) for 80 bit numbers, from compiler-rt's interface; infinities as C99's annex G wants them */
EXPORT long double _Complex __mulxc3(long double a, long double b, long double c, long double d)
{
    union { long double _Complex z; long double p[2]; } r;
    long double ac = a * c, bd = b * d, ad = a * d, bc = b * c;
    r.p[0] = ac - bd, r.p[1] = ad + bc;
    if (isnan(r.p[0]) && isnan(r.p[1])) {
        int again = 0;
        if (isinf(a) || isinf(b)) {
            a = copysignl(isinf(a) ? 1 : 0, a), b = copysignl(isinf(b) ? 1 : 0, b);
            if (isnan(c)) c = copysignl(0, c);
            if (isnan(d)) d = copysignl(0, d);
            again = 1;
        }
        if (isinf(c) || isinf(d)) {
            c = copysignl(isinf(c) ? 1 : 0, c), d = copysignl(isinf(d) ? 1 : 0, d);
            if (isnan(a)) a = copysignl(0, a);
            if (isnan(b)) b = copysignl(0, b);
            again = 1;
        }
        if (again) r.p[0] = INFINITY * (a * c - b * d), r.p[1] = INFINITY * (a * d + b * c);
    }
    return r.z;
}
#endif

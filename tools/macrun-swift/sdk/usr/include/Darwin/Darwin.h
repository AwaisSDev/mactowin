/* The part of the C library (Apple's libSystem) maclayer's Swift SDK exposes as module Darwin. */
#pragma once
#include <stddef.h>
#include <stdint.h>
#include <stdbool.h>
#include <os/lock.h>

double acos(double);
float acosf(float);
double asin(double);
float asinf(float);
double atan(double);
float atanf(float);
double cos(double);
float cosf(float);
double sin(double);
float sinf(float);
double tan(double);
float tanf(float);
double acosh(double);
float acoshf(float);
double asinh(double);
float asinhf(float);
double atanh(double);
float atanhf(float);
double cosh(double);
float coshf(float);
double sinh(double);
float sinhf(float);
double tanh(double);
float tanhf(float);
double exp(double);
float expf(float);
double exp2(double);
float exp2f(float);
double expm1(double);
float expm1f(float);
double log(double);
float logf(float);
double log10(double);
float log10f(float);
double log1p(double);
float log1pf(float);
double log2(double);
float log2f(float);
double logb(double);
float logbf(float);
double cbrt(double);
float cbrtf(float);
double erf(double);
float erff(float);
double erfc(double);
float erfcf(float);
double tgamma(double);
float tgammaf(float);
double lgamma(double);
double remquo(double, double, int * _Nonnull);
float remquof(float, float, int * _Nonnull);
double nan(const char * _Nonnull);
float nanf(const char * _Nonnull);
double jn(int, double);
double yn(int, double);
float lgammaf(float);
double sqrt(double);
float sqrtf(float);
double ceil(double);
float ceilf(float);
double floor(double);
float floorf(float);
double round(double);
float roundf(float);
double trunc(double);
float truncf(float);
double nearbyint(double);
float nearbyintf(float);
double rint(double);
float rintf(float);
double fabs(double);
float fabsf(float);
double atan2(double, double);
float atan2f(float, float);
double hypot(double, double);
float hypotf(float, float);
double pow(double, double);
float powf(float, float);
double copysign(double, double);
float copysignf(float, float);
double fmod(double, double);
float fmodf(float, float);
double remainder(double, double);
float remainderf(float, float);
double fmax(double, double);
float fmaxf(float, float);
double fmin(double, double);
float fminf(float, float);
double fdim(double, double);
float fdimf(float, float);
double nextafter(double, double);
float nextafterf(float, float);
double fma(double, double, double);
float fmaf(float, float, float);
double ldexp(double, int);
double frexp(double, int *);
double modf(double, double *);
double scalbn(double, int);
long lround(double);

void exit(int) __attribute__((noreturn));
void abort(void) __attribute__((noreturn));
void *malloc(size_t);
void free(void *);
char *getenv(const char *);
int atoi(const char *);
unsigned int sleep(unsigned int);
int usleep(unsigned int);
int getpid(void);
typedef long time_t;
time_t time(time_t *);
int rand(void);
void srand(unsigned int);
uint32_t arc4random(void);
uint32_t arc4random_uniform(uint32_t);
size_t strlen(const char *);
int puts(const char *);
int putchar(int);
struct __sbuf { unsigned char *_base; int _size; };
typedef struct __sFILE {
    unsigned char *_p; int _r; int _w; short _flags; short _file; struct __sbuf _bf; int _lbfsize;
    void *_cookie; int (*_close)(void *); int (*_read)(void *, char *, int);
    long long (*_seek)(void *, long long, int); int (*_write)(void *, const char *, int);
    struct __sbuf _ub; void *_extra; int _ur; unsigned char _ubuf[3]; unsigned char _nbuf[1];
    struct __sbuf _lb; int _blksize; long long _offset;
} FILE;
extern FILE *__stdinp;
extern FILE *__stdoutp;
extern FILE *__stderrp;
int fputs(const char *, FILE *);
int fflush(FILE *);
#define stdin __stdinp
#define stdout __stdoutp
#define stderr __stderrp

#define M_PI 3.14159265358979323846264338327950288
#define M_E 2.71828182845904523536028747135266250

/* memory, for Foundation's Data */
void *calloc(size_t, size_t);
void *realloc(void *, size_t);
size_t malloc_size(const void *);
size_t malloc_good_size(size_t);
void *memmove(void *, const void *, size_t);
void *memcpy(void *, const void *, size_t);
void *memset(void *, int, size_t);
int memcmp(const void *, const void *, size_t);
int munmap(void *, size_t);

/* for the Swift Darwin overlay */
typedef int32_t OSStatus;
typedef unsigned short mode_t;
typedef void (*sig_t)(int);
typedef int sem_t;
typedef int kern_return_t;
typedef long long off_t;
typedef int pid_t;
int *__error(void);
char ***_NSGetEnviron(void);
int maclayer_open(const char *path, int oflag, mode_t mode);
int maclayer_openat(int fd, const char *path, int oflag, mode_t mode);
int maclayer_fcntl(int fd, int cmd, long value);
int maclayer_ioctl(int fd, unsigned long request, long value);
int close(int);
long read(int, void *, size_t);
long write(int, const void *, size_t);
int unlink(const char *);
#define O_RDONLY 0x0000
#define O_WRONLY 0x0001
#define O_RDWR 0x0002
#define O_APPEND 0x0008
#define O_CREAT 0x0200
#define O_TRUNC 0x0400
#define O_EXCL 0x0800

/* <uuid/uuid.h> */
typedef unsigned char uuid_t[16];
typedef char uuid_string_t[37];
void uuid_generate_random(unsigned char * _Nonnull out);
int uuid_parse(const char * _Nonnull in, unsigned char * _Nonnull uu);
void uuid_unparse(const unsigned char * _Nonnull uu, char * _Nonnull out);

/* threads and locks (layouts as on a Mac) */
typedef struct { long __sig; char __opaque[56]; } pthread_mutex_t;
typedef struct { long __sig; char __opaque[8]; } pthread_mutexattr_t;
typedef struct { long __sig; char __opaque[40]; } pthread_cond_t;
typedef struct { long __sig; char __opaque[8]; } pthread_condattr_t;
typedef struct { long __sig; char __opaque[192]; } pthread_rwlock_t;
typedef struct { long __sig; char __opaque[16]; } pthread_rwlockattr_t;
typedef struct { long __sig; char __opaque[56]; } pthread_attr_t;
typedef struct { long __sig; char __opaque[8]; } pthread_once_t;
typedef struct _opaque_pthread_t { long __sig; void * _Nullable __cleanup_stack; char __opaque[8176]; } *pthread_t;
typedef unsigned long pthread_key_t;
#define PTHREAD_MUTEX_NORMAL 0
#define PTHREAD_MUTEX_ERRORCHECK 1
#define PTHREAD_MUTEX_RECURSIVE 2
#define PTHREAD_MUTEX_DEFAULT PTHREAD_MUTEX_NORMAL
int pthread_mutexattr_init(pthread_mutexattr_t * _Nonnull);
int pthread_mutexattr_settype(pthread_mutexattr_t * _Nonnull, int);
int pthread_mutexattr_destroy(pthread_mutexattr_t * _Nonnull);
int pthread_mutex_init(pthread_mutex_t * _Nonnull, const pthread_mutexattr_t * _Nullable);
int pthread_mutex_destroy(pthread_mutex_t * _Nonnull);
int pthread_mutex_lock(pthread_mutex_t * _Nonnull);
int pthread_mutex_trylock(pthread_mutex_t * _Nonnull);
int pthread_mutex_unlock(pthread_mutex_t * _Nonnull);
int pthread_cond_init(pthread_cond_t * _Nonnull, const pthread_condattr_t * _Nullable);
int pthread_cond_destroy(pthread_cond_t * _Nonnull);
int pthread_cond_wait(pthread_cond_t * _Nonnull, pthread_mutex_t * _Nonnull);
int pthread_cond_signal(pthread_cond_t * _Nonnull);
int pthread_cond_broadcast(pthread_cond_t * _Nonnull);
int pthread_rwlock_init(pthread_rwlock_t * _Nonnull, const pthread_rwlockattr_t * _Nullable);
int pthread_rwlock_destroy(pthread_rwlock_t * _Nonnull);
int pthread_rwlock_rdlock(pthread_rwlock_t * _Nonnull);
int pthread_rwlock_wrlock(pthread_rwlock_t * _Nonnull);
int pthread_rwlock_unlock(pthread_rwlock_t * _Nonnull);
int pthread_key_create(pthread_key_t * _Nonnull, void (* _Nullable)(void * _Nonnull));
int pthread_key_delete(pthread_key_t);
void * _Nullable pthread_getspecific(pthread_key_t);
int pthread_setspecific(pthread_key_t, const void * _Nullable);
pthread_t _Nonnull pthread_self(void);
int pthread_main_np(void);
int pthread_equal(pthread_t _Nullable, pthread_t _Nullable);
int sched_yield(void);

/* text, memory, numbers */
char * _Nullable strchr(const char * _Nonnull, int);
char * _Nullable strrchr(const char * _Nonnull, int);
char * _Nullable strstr(const char * _Nonnull, const char * _Nonnull);
int strcmp(const char * _Nonnull, const char * _Nonnull);
int strncmp(const char * _Nonnull, const char * _Nonnull, size_t);
int strcasecmp(const char * _Nonnull, const char * _Nonnull);
char * _Nonnull strcpy(char * _Nonnull, const char * _Nonnull);
char * _Nonnull strncpy(char * _Nonnull, const char * _Nonnull, size_t);
size_t strlcpy(char * _Nonnull, const char * _Nonnull, size_t);
size_t strlcat(char * _Nonnull, const char * _Nonnull, size_t);
char * _Nullable strdup(const char * _Nullable);
char * _Nonnull strerror(int);
long strtol(const char * _Nonnull, char * _Nullable * _Nullable, int);
unsigned long strtoul(const char * _Nonnull, char * _Nullable * _Nullable, int);
double strtod(const char * _Nonnull, char * _Nullable * _Nullable);
void * _Nullable memchr(const void * _Nonnull, int, size_t);
void bzero(void * _Nonnull, size_t);
int posix_memalign(void * _Nullable * _Nonnull, size_t, size_t);
void * _Nullable aligned_alloc(size_t, size_t);
void arc4random_buf(void * _Nonnull, size_t);
void qsort(void * _Nonnull, size_t, size_t, int (* _Nonnull)(const void * _Nullable, const void * _Nullable));
int setenv(const char * _Nonnull, const char * _Nonnull, int);
int unsetenv(const char * _Nonnull);
long lrint(double);
long long llround(double);
long lroundf(float);
int ilogb(double);
int isatty(int);
int fputc(int, FILE * _Nullable);
int fclose(FILE * _Nullable);
FILE * _Nullable fopen(const char * _Nonnull, const char * _Nonnull);
size_t fwrite(const void * _Nonnull, size_t, size_t, FILE * _Nullable);
size_t fread(void * _Nonnull, size_t, size_t, FILE * _Nullable);
long sysconf(int);
#define _SC_PAGESIZE 29
unsigned int getuid(void);

/* time */
struct timeval { time_t tv_sec; int tv_usec; };
struct tm { int tm_sec, tm_min, tm_hour, tm_mday, tm_mon, tm_year, tm_wday, tm_yday, tm_isdst; long tm_gmtoff; char * _Nullable tm_zone; };
#include <mach/clock_types.h>
uint64_t mach_continuous_time(void);
int gettimeofday(struct timeval * _Nullable, void * _Nullable);
struct tm * _Nullable localtime_r(const time_t * _Nonnull, struct tm * _Nonnull);
struct tm * _Nullable gmtime_r(const time_t * _Nonnull, struct tm * _Nonnull);
uint64_t clock_gettime_nsec_np(int);
#define CLOCK_REALTIME 0
#define CLOCK_MONOTONIC 6
#define CLOCK_MONOTONIC_RAW 4
#define CLOCK_UPTIME_RAW 8

/* libraries */
void * _Nullable dlopen(const char * _Nullable, int);
void * _Nullable dlsym(void * _Nullable, const char * _Nonnull);
int dlclose(void * _Nonnull);
char * _Nullable dlerror(void);
typedef struct dl_info { const char * _Nullable dli_fname; void * _Nullable dli_fbase; const char * _Nullable dli_sname; void * _Nullable dli_saddr; } Dl_info;
int dladdr(const void * _Nonnull, Dl_info * _Nonnull);
#define RTLD_LAZY 0x1
#define RTLD_NOW 0x2
#define RTLD_LOCAL 0x4
#define RTLD_GLOBAL 0x8
#define RTLD_NOLOAD 0x10
void flockfile(FILE * _Nonnull);
void funlockfile(FILE * _Nonnull);
struct tm * _Nullable localtime(const time_t * _Nonnull);
int snprintf(char * _Nullable, size_t, const char * _Nonnull, ...);
uint32_t _dyld_image_count(void);
const char * _Nullable _dyld_get_image_name(uint32_t);
const struct mach_header * _Nullable _dyld_get_image_header(uint32_t);
int printf(const char * _Nonnull, ...);
struct tm * _Nullable gmtime(const time_t * _Nonnull);
time_t mktime(struct tm * _Nonnull);
size_t strftime(char * _Nonnull, size_t, const char * _Nonnull, const struct tm * _Nonnull);

/* --- processes, terminals, memory */
#define STDIN_FILENO 0
#define STDOUT_FILENO 1
#define STDERR_FILENO 2
struct winsize { unsigned short ws_row, ws_col, ws_xpixel, ws_ypixel; };
int sysctl(int * _Nonnull, unsigned, void * _Nullable, size_t * _Nullable, void * _Nullable, size_t);
#define CTL_KERN 1
#define KERN_PROC 14
#define KERN_PROC_PID 1
#define P_TRACED 0x00000800
struct extern_proc { char p_un[16]; void * _Nullable p_vmspace; void * _Nullable p_sigacts; int p_flag; char p_stat; pid_t p_pid; pid_t p_oppid; char p_rest[248]; };
struct kinfo_proc { struct extern_proc kp_proc; char kp_eproc[352]; };
size_t malloc_good_size(size_t size);
double __exp10(double);
float __exp10f(float);

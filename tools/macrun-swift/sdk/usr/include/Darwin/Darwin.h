/* The part of the C library (Apple's libSystem) mactowin's Swift SDK exposes as module Darwin. */
#pragma once
#include <stddef.h>
#include <stdint.h>
#include <stdbool.h>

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
int mactowin_open(const char *path, int oflag, mode_t mode);
int mactowin_openat(int fd, const char *path, int oflag, mode_t mode);
int mactowin_fcntl(int fd, int cmd, long value);
int mactowin_ioctl(int fd, unsigned long request, long value);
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

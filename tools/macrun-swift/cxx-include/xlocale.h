/* libc++ asks for this on a Mac; the C library's own headers have it all with _GNU_SOURCE. */
#pragma once
#include <locale.h>
#include <wchar.h>
#include <wctype.h>
#include <stdlib.h>
#include <time.h>
#include <stdio.h>
#ifdef __cplusplus
extern "C" {
#endif
/* numbers are written the same in every locale here */
static inline long long strtoll_l(const char *s, char **e, int base, locale_t l) { (void)l; return strtoll(s, e, base); }
static inline unsigned long long strtoull_l(const char *s, char **e, int base, locale_t l) { (void)l; return strtoull(s, e, base); }
#define snprintf_l(s, n, l, ...) snprintf(s, n, __VA_ARGS__)
#define asprintf_l(s, l, ...) asprintf(s, __VA_ARGS__)
#define sscanf_l(s, l, ...) sscanf(s, __VA_ARGS__)
#ifdef __cplusplus
}
#endif

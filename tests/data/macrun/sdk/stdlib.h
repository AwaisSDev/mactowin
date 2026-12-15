#pragma once
#include <stddef.h>
void *malloc(size_t); void free(void *); void *calloc(size_t, size_t); void *realloc(void *, size_t);
void exit(int) __attribute__((noreturn));
int atoi(const char *); long strtol(const char *, char **, int); double strtod(const char *, char **);
void qsort(void *, size_t, size_t, int (*)(const void *, const void *));
char *getenv(const char *); int abs(int); int rand(void); void srand(unsigned);

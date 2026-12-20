/* mactowin's Swift SDK: <string.h> (what the dispatch headers need) */
#pragma once
#include <sys/types.h>
void *memcpy(void *, const void *, size_t); void *memmove(void *, const void *, size_t); void *memset(void *, int, size_t); int memcmp(const void *, const void *, size_t); size_t strlen(const char *);

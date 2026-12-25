/* <malloc/malloc.h>: what the packages need of it. */
#pragma once
#include <stddef.h>
#include <stdlib.h>
#ifdef __cplusplus
extern "C" {
#endif
typedef struct _malloc_zone_t malloc_zone_t;
size_t malloc_size(const void *);
size_t malloc_good_size(size_t);
malloc_zone_t *malloc_default_zone(void);
malloc_zone_t *malloc_create_zone(size_t, unsigned);
void malloc_set_zone_name(malloc_zone_t *, const char *);
void *malloc_zone_malloc(malloc_zone_t *, size_t);
void *malloc_zone_calloc(malloc_zone_t *, size_t, size_t);
void *malloc_zone_realloc(malloc_zone_t *, void *, size_t);
void malloc_zone_free(malloc_zone_t *, void *);
void malloc_destroy_zone(malloc_zone_t *);
#ifdef __cplusplus
}
#endif

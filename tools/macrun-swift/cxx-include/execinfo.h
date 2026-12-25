/* <execinfo.h>: who called whom. */
#pragma once
#include <stdint.h>
#include <uuid/uuid.h>
#ifdef __cplusplus
extern "C" {
#endif
struct image_offset {
    uuid_t uuid;
    uint32_t offset;
};
int backtrace(void **array, int size);
char **backtrace_symbols(void *const *array, int size);
void backtrace_symbols_fd(void *const *array, int size, int fd);
void backtrace_image_offsets(void *const *array, struct image_offset *image_offsets, int size);
#ifdef __cplusplus
}
#endif

/* The C library's, with what only a Mac has. */
#pragma once
#define pthread_setname_np mactowin_other_setname
#include_next <pthread.h>
#undef pthread_setname_np
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif
int pthread_main_np(void);
void *pthread_get_stackaddr_np(pthread_t);
size_t pthread_get_stacksize_np(pthread_t);
int pthread_threadid_np(pthread_t, uint64_t *);
int pthread_setname_np(const char *);
#ifdef __cplusplus
}
#endif

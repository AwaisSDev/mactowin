/* What OpenCombine has in C++ (Sources/COpenCombineHelpers), on macOS's own locks: numbers for identifiers, a plain and a
 * recursive lock, and a stop for the debugger. mactowin's own, MIT. */
#include "COpenCombineHelpers.h"
#include <os/lock.h>
#include <pthread.h>
#include <signal.h>
#include <stdlib.h>

static uint64_t last;

uint64_t opencombine_next_combine_identifier(void) { return __atomic_fetch_add(&last, 1, __ATOMIC_RELAXED); }

OpenCombineUnfairLock opencombine_unfair_lock_alloc(void) {
    OpenCombineUnfairLock made = { calloc(1, sizeof(os_unfair_lock)) };
    return made;
}
void opencombine_unfair_lock_lock(OpenCombineUnfairLock l) { os_unfair_lock_lock(l.opaque); }
void opencombine_unfair_lock_unlock(OpenCombineUnfairLock l) { os_unfair_lock_unlock(l.opaque); }
void opencombine_unfair_lock_assert_owner(OpenCombineUnfairLock l) { os_unfair_lock_assert_owner(l.opaque); }
void opencombine_unfair_lock_dealloc(OpenCombineUnfairLock l) { free(l.opaque); }

OpenCombineUnfairRecursiveLock opencombine_unfair_recursive_lock_alloc(void) {
    pthread_mutex_t *mutex = calloc(1, sizeof *mutex);
    pthread_mutexattr_t kind;
    pthread_mutexattr_init(&kind);
    pthread_mutexattr_settype(&kind, PTHREAD_MUTEX_RECURSIVE);
    pthread_mutex_init(mutex, &kind);
    pthread_mutexattr_destroy(&kind);
    OpenCombineUnfairRecursiveLock made = { mutex };
    return made;
}
void opencombine_unfair_recursive_lock_lock(OpenCombineUnfairRecursiveLock l) { pthread_mutex_lock(l.opaque); }
void opencombine_unfair_recursive_lock_unlock(OpenCombineUnfairRecursiveLock l) { pthread_mutex_unlock(l.opaque); }
void opencombine_unfair_recursive_lock_dealloc(OpenCombineUnfairRecursiveLock l) {
    pthread_mutex_destroy(l.opaque);
    free(l.opaque);
}

void opencombine_stop_in_debugger(void) { raise(SIGTRAP); }

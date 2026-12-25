/* The part of Apple's os/lock.h that maclayer's os overlay needs (maclayer's Swift SDK). */
#pragma once
#include <stdint.h>
#include <stdbool.h>
typedef struct os_unfair_lock_s { uint32_t _os_unfair_lock_opaque; } os_unfair_lock, *os_unfair_lock_t;
#define OS_UNFAIR_LOCK_INIT ((os_unfair_lock){0})
#ifdef __cplusplus
extern "C" {
#endif
extern void os_unfair_lock_lock(os_unfair_lock_t _Nonnull lock);
extern bool os_unfair_lock_trylock(os_unfair_lock_t _Nonnull lock);
extern void os_unfair_lock_unlock(os_unfair_lock_t _Nonnull lock);
extern void os_unfair_lock_assert_owner(const os_unfair_lock * _Nonnull lock);
extern void os_unfair_lock_assert_not_owner(const os_unfair_lock * _Nonnull lock);
#ifdef __cplusplus
}
#endif

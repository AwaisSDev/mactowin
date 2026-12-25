/* The part of Apple's os/log.h that mactowin's os overlay needs (mactowin's Swift SDK). */
#pragma once
#ifdef __OBJC__
#include <objc/NSObject.h>
#endif
#include <stdint.h>
#ifdef __OBJC__
__attribute__((visibility("default"))) __attribute__((swift_name("OSLog")))
@interface OS_os_log : NSObject
@end
#endif
typedef uint8_t os_log_type_t __attribute__((swift_wrapper(struct))) __attribute__((swift_name("OSLogType")));
typedef uint8_t os_signpost_type_t __attribute__((swift_wrapper(struct))) __attribute__((swift_name("OSSignpostType")));

/* C's way to it; nobody reads the log here */
#ifndef __swift__
#ifdef __OBJC__
typedef OS_os_log *os_log_t;
#else
typedef struct os_log_s *os_log_t;
#endif
#ifdef __cplusplus
extern "C" {
#endif
os_log_t _Nonnull os_log_create(const char * _Nonnull subsystem, const char * _Nonnull category);
#ifdef __cplusplus
}
#endif
#define os_log(log, ...) ((void)(log))
#define os_log_info(log, ...) ((void)(log))
#define os_log_debug(log, ...) ((void)(log))
#define os_log_error(log, ...) ((void)(log))
#define os_log_fault(log, ...) ((void)(log))
#endif

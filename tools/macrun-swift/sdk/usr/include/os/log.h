/* The part of Apple's os/log.h that mactowin's os overlay needs (mactowin's Swift SDK). */
#pragma once
#include <objc/NSObject.h>
#include <stdint.h>
__attribute__((visibility("default"))) __attribute__((swift_name("OSLog")))
@interface OS_os_log : NSObject
@end
typedef uint8_t os_log_type_t __attribute__((swift_wrapper(struct))) __attribute__((swift_name("OSLogType")));

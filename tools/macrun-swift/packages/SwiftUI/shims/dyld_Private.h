/* The loader's private interface, as far as OpenSwiftUI uses it: maclayer's own declarations (MIT). */
#pragma once
#include "OpenSwiftUIBase.h"
#include <stdint.h>
#include <stdbool.h>
typedef uint32_t dyld_platform_t;
#define DYLD_PLATFORM_UNKNOWN 0
#define DYLD_PLATFORM_MACOS 1
#define DYLD_PLATFORM_IOS 2
#define DYLD_PLATFORM_TVOS 3
#define DYLD_PLATFORM_WATCHOS 4
#define DYLD_PLATFORM_MACCATALYST 6
#define DYLD_PLATFORM_VISIONOS 11
typedef struct { dyld_platform_t platform; uint32_t version; } dyld_build_version_t;
bool dyld_program_sdk_at_least(dyld_build_version_t version);
bool dyld_program_minos_at_least(dyld_build_version_t version);
dyld_platform_t dyld_get_active_platform(void);
dyld_platform_t dyld_get_base_platform(dyld_platform_t platform);

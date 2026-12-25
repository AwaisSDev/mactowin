/* maclayer's Swift SDK: availability macros (no restrictions: maclayer presents macOS 15). */
#pragma once
#include <os/availability.h>
#define __OSX_AVAILABLE_STARTING(a, b)
#define __OSX_AVAILABLE_BUT_DEPRECATED(a, b, c, d)
#define __OSX_AVAILABLE_BUT_DEPRECATED_MSG(a, b, c, d, m)
#define __OSX_AVAILABLE(v)
#define __IOS_AVAILABLE(v)
#define __TVOS_AVAILABLE(v)
#define __WATCHOS_AVAILABLE(v)
#define __OSX_DEPRECATED(a, b, m)
#define __IOS_DEPRECATED(a, b, m)
#define __TVOS_DEPRECATED(a, b, m)
#define __WATCHOS_DEPRECATED(a, b, m)
#define __OSX_UNAVAILABLE
#define __IOS_UNAVAILABLE
#define __TVOS_UNAVAILABLE
#define __WATCHOS_UNAVAILABLE
#define __IOS_PROHIBITED
#define __TVOS_PROHIBITED
#define __WATCHOS_PROHIBITED
#define __MAC_OS_X_VERSION_MIN_REQUIRED 130000
#define __MAC_10_12 101200

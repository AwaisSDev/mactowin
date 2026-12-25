/* The base of Apple's CoreFoundation headers (mactowin's Swift SDK): the plain types, the marks the other headers use, and what
 * concerns every object. Names, types and ABI match Apple's. The rest is made by tools/macrun-swift/headers.py. */
#pragma once
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <stdarg.h>
#include <sys/types.h>
#include <dispatch/dispatch.h>

#define CF_BRIDGED_TYPE(T) __attribute__((objc_bridge(T)))
#define CF_BRIDGED_MUTABLE_TYPE(T) __attribute__((objc_bridge_mutable(T)))
#define CF_SWIFT_NAME(n) __attribute__((swift_name(#n)))
#define CF_REFINED_FOR_SWIFT __attribute__((swift_private))
#define CF_ASSUME_NONNULL_BEGIN _Pragma("clang assume_nonnull begin")
#define CF_ASSUME_NONNULL_END _Pragma("clang assume_nonnull end")
#define CF_RETURNS_RETAINED __attribute__((cf_returns_retained))
#define CF_RETURNS_NOT_RETAINED __attribute__((cf_returns_not_retained))
#define CF_IMPLICIT_BRIDGING_ENABLED _Pragma("clang arc_cf_code_audited begin")
#define CF_IMPLICIT_BRIDGING_DISABLED _Pragma("clang arc_cf_code_audited end")
#define CF_ENUM(type, name) enum __attribute__((enum_extensibility(open))) name : type name; enum name : type
#define CF_CLOSED_ENUM(type, name) enum __attribute__((enum_extensibility(closed))) name : type name; enum name : type
#define CF_OPTIONS(type, name) enum __attribute__((flag_enum, enum_extensibility(open))) name : type name; enum name : type
#define CF_TYPED_ENUM __attribute__((swift_wrapper(enum)))
#define CF_TYPED_EXTENSIBLE_ENUM __attribute__((swift_wrapper(struct)))
#define CF_EXPORT extern
#define CF_INLINE static __inline__ __attribute__((always_inline))

CF_ASSUME_NONNULL_BEGIN
typedef unsigned char Boolean;
typedef unsigned short UniChar;
typedef unsigned int UTF32Char;
typedef int OSStatus;
typedef uint32_t FourCharCode;
typedef FourCharCode OSType;
typedef float Float32;
typedef double Float64;
typedef unsigned long CFTypeID;
typedef unsigned long CFOptionFlags;
typedef unsigned long CFHashCode;
typedef signed long CFIndex;
typedef double CFTimeInterval;
typedef CFTimeInterval CFAbsoluteTime;
typedef uint32_t CFStringEncoding;
typedef const CF_BRIDGED_TYPE(id) void *CFTypeRef;
typedef const struct CF_BRIDGED_TYPE(id) __CFString *CFStringRef;
typedef struct CF_BRIDGED_MUTABLE_TYPE(id) __CFString *CFMutableStringRef;
typedef const struct CF_BRIDGED_TYPE(id) __CFAllocator *CFAllocatorRef;
typedef CFTypeRef CFPropertyListRef;
typedef struct { CFIndex location; CFIndex length; } CFRange;
typedef CF_ENUM(CFIndex, CFComparisonResult) { kCFCompareLessThan = -1L, kCFCompareEqualTo = 0, kCFCompareGreaterThan = 1 };
typedef CFComparisonResult (*CFComparatorFunction)(const void *_Nullable val1, const void *_Nullable val2, void *_Nullable context);
CF_INLINE CFRange CFRangeMake(CFIndex loc, CFIndex len) { CFRange r = {loc, len}; return r; }

CF_EXPORT const CFAllocatorRef _Nullable kCFAllocatorDefault;
CF_EXPORT const CFAllocatorRef kCFAllocatorSystemDefault;
CF_EXPORT const CFAllocatorRef kCFAllocatorMalloc;
CF_EXPORT const CFAllocatorRef kCFAllocatorNull;
CF_EXPORT CFTypeID CFGetTypeID(CFTypeRef _Nullable cf);
CF_EXPORT CFStringRef _Null_unspecified CFCopyTypeIDDescription(CFTypeID type_id) CF_RETURNS_RETAINED;
CF_EXPORT CFTypeRef _Null_unspecified CFRetain(CFTypeRef _Null_unspecified cf);
CF_EXPORT void CFRelease(CFTypeRef _Null_unspecified cf);
CF_EXPORT CFTypeRef _Null_unspecified CFAutorelease(CFTypeRef CF_RETURNS_RETAINED _Null_unspecified arg);
CF_EXPORT CFIndex CFGetRetainCount(CFTypeRef _Null_unspecified cf);
CF_EXPORT Boolean CFEqual(CFTypeRef _Null_unspecified cf1, CFTypeRef _Null_unspecified cf2);
CF_EXPORT CFHashCode CFHash(CFTypeRef _Null_unspecified cf);
CF_EXPORT CFStringRef _Null_unspecified CFCopyDescription(CFTypeRef _Null_unspecified cf) CF_RETURNS_RETAINED;
CF_ASSUME_NONNULL_END

#include "CoreFoundationGenerated.h"

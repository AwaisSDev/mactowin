/* The base of Apple's CoreFoundation headers (maclayer's Swift SDK): the plain types, the marks the other headers use, and what
 * concerns every object. Names, types and ABI match Apple's. The rest is made by tools/macrun-swift/headers.py. */
#pragma once
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <stdarg.h>
#include <sys/types.h>
#include <dispatch/dispatch.h>
#include <os/availability.h>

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
#ifdef __cplusplus
#define CF_OPTIONS(type, name) type name; enum __attribute__((flag_enum, enum_extensibility(open))) : name
#else
#define CF_OPTIONS(type, name) enum __attribute__((flag_enum, enum_extensibility(open))) name : type name; enum name : type
#endif
#define CF_TYPED_ENUM __attribute__((swift_wrapper(enum)))
#define CF_TYPED_EXTENSIBLE_ENUM __attribute__((swift_wrapper(struct)))
#ifdef __cplusplus
#define CF_EXPORT extern "C"
#define CF_EXTERN_C_BEGIN extern "C" {
#define CF_EXTERN_C_END }
#else
#define CF_EXPORT extern
#define CF_EXTERN_C_BEGIN
#define CF_EXTERN_C_END
#endif
#define CFSTR(text) ((CFStringRef)__builtin___CFStringMakeConstantString("" text ""))
#define CF_BOXABLE __attribute__((objc_boxable))
#define CF_RELATED_TYPE(T, C, I) __attribute__((objc_bridge_related(T, C, I)))
#define CF_CONSUMED __attribute__((cf_consumed))
#define CF_RELEASES_ARGUMENT CF_CONSUMED
#define CF_NOESCAPE __attribute__((noescape))
#define CF_STRING_ENUM CF_TYPED_ENUM
#define CF_ERROR_ENUM(type, name) CF_ENUM(type, name)
#define CF_WARN_UNUSED_RESULT __attribute__((warn_unused_result))
#define CF_SWIFT_BRIDGED_TYPEDEF __attribute__((swift_bridged_typedef))
#define CF_SWIFT_UNAVAILABLE(m) __attribute__((availability(swift, unavailable)))
#define CF_FORMAT_FUNCTION(F, A) __attribute__((format(CFString, F, A)))
#define CF_FORMAT_ARGUMENT(A) __attribute__((format_arg(A)))
#define CF_AVAILABLE(...)
#define CF_AVAILABLE_MAC(...)
#define CF_AVAILABLE_IOS(...)
#define CF_DEPRECATED(...)
#define CF_DEPRECATED_MAC(...)
#define CF_DEPRECATED_IOS(...)
#define CF_UNAVAILABLE(...)
#define CF_RETURNS_RETAINED __attribute__((cf_returns_retained))
#define CF_INLINE static __inline__ __attribute__((always_inline))

CF_ASSUME_NONNULL_BEGIN
typedef uint8_t UInt8;
typedef int8_t SInt8;
typedef uint16_t UInt16;
typedef int16_t SInt16;
typedef uint32_t UInt32;
typedef int32_t SInt32;
typedef uint64_t UInt64;
typedef int64_t SInt64;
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
typedef const struct CF_BRIDGED_TYPE(NSString) __CFString *CFStringRef;
typedef struct CF_BRIDGED_MUTABLE_TYPE(NSMutableString) __CFString *CFMutableStringRef;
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

enum { kCFNotFound = -1 };
enum { kCFStringTokenizerUnitWord = 0, kCFStringTokenizerUnitSentence = 1, kCFStringTokenizerUnitParagraph = 2, kCFStringTokenizerUnitLineBreak = 3,
       kCFStringTokenizerUnitWordBoundary = 4, kCFStringTokenizerAttributeLatinTranscription = 1 << 16, kCFStringTokenizerAttributeLanguage = 1 << 17 };
#include "CoreFoundationGenerated.h"

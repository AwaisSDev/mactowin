/* The slice of CoreFoundation's headers cftest uses, written out so it builds without Apple's SDK.
 * Types and calling conventions match the SDK's. */
#pragma once
#include <stdint.h>
#include <stddef.h>
typedef unsigned char Boolean;
typedef long CFIndex;
typedef unsigned long CFTypeID;
typedef unsigned long CFOptionFlags;
typedef uint32_t CFStringEncoding;
typedef double CFTimeInterval;
typedef CFTimeInterval CFAbsoluteTime;
typedef long CFComparisonResult;
typedef struct { CFIndex location, length; } CFRange;
typedef const void *CFTypeRef;
typedef const struct __CFAllocator *CFAllocatorRef;
typedef const struct __CFString *CFStringRef;
typedef struct __CFString *CFMutableStringRef;
typedef const struct __CFArray *CFArrayRef;
typedef struct __CFArray *CFMutableArrayRef;
typedef const struct __CFDictionary *CFDictionaryRef;
typedef struct __CFDictionary *CFMutableDictionaryRef;
typedef const struct __CFNumber *CFNumberRef;
typedef const struct __CFBoolean *CFBooleanRef;
typedef const struct __CFData *CFDataRef;
typedef const struct __CFURL *CFURLRef;
typedef const struct __CFUUID *CFUUIDRef;
typedef struct __CFRunLoop *CFRunLoopRef;
typedef struct __CFRunLoopTimer *CFRunLoopTimerRef;
typedef struct __CFNotificationCenter *CFNotificationCenterRef;
typedef CFStringRef CFRunLoopMode;
typedef CFStringRef CFNotificationName;
typedef CFTypeRef CFPropertyListRef;
typedef struct { uint8_t b[16]; } CFUUIDBytes;
typedef struct { CFIndex version; void *info; const void *retain; const void *release; const void *copyDescription; }
    CFRunLoopTimerContext;
typedef void (*CFRunLoopTimerCallBack)(CFRunLoopTimerRef timer, void *info);
typedef void (*CFNotificationCallback)(CFNotificationCenterRef center, void *observer, CFNotificationName name,
                                       const void *object, CFDictionaryRef userInfo);
typedef struct { CFIndex version; const void *retain, *release, *copyDescription, *equal, *hash; } CFDictionaryKeyCallBacks;
typedef struct { CFIndex version; const void *retain, *release, *copyDescription, *equal; } CFDictionaryValueCallBacks;
typedef struct { CFIndex version; const void *retain, *release, *copyDescription, *equal; } CFArrayCallBacks;

#define CFSTR(s) ((CFStringRef)__builtin___CFStringMakeConstantString("" s ""))
#define kCFStringEncodingUTF8 0x08000100
#define kCFNumberSInt32Type 3
#define kCFNumberDoubleType 13
#define kCFNumberSInt64Type 4
#define kCFCompareCaseInsensitive 1
#define kCFCompareNumerically 64
#define kCFURLPOSIXPathStyle 0
#define kCFPropertyListXMLFormat_v1_0 100
#define kCFPropertyListImmutable 0

extern const CFAllocatorRef kCFAllocatorDefault;
extern const CFBooleanRef kCFBooleanTrue, kCFBooleanFalse;
extern const CFArrayCallBacks kCFTypeArrayCallBacks;
extern const CFDictionaryKeyCallBacks kCFTypeDictionaryKeyCallBacks;
extern const CFDictionaryValueCallBacks kCFTypeDictionaryValueCallBacks;
extern const CFRunLoopMode kCFRunLoopDefaultMode;
extern const CFStringRef kCFPreferencesCurrentApplication;

CFTypeID CFGetTypeID(CFTypeRef);
CFTypeID CFStringGetTypeID(void), CFNumberGetTypeID(void), CFBooleanGetTypeID(void), CFArrayGetTypeID(void),
    CFDictionaryGetTypeID(void);
void CFRelease(CFTypeRef);
CFTypeRef CFRetain(CFTypeRef);
Boolean CFEqual(CFTypeRef, CFTypeRef);

CFStringRef CFStringCreateWithCString(CFAllocatorRef, const char *, CFStringEncoding);
CFStringRef CFStringCreateWithFormat(CFAllocatorRef, CFDictionaryRef, CFStringRef, ...);
CFMutableStringRef CFStringCreateMutable(CFAllocatorRef, CFIndex);
CFIndex CFStringGetLength(CFStringRef);
Boolean CFStringGetCString(CFStringRef, char *, CFIndex, CFStringEncoding);
CFComparisonResult CFStringCompare(CFStringRef, CFStringRef, CFOptionFlags);
CFRange CFStringFind(CFStringRef, CFStringRef, CFOptionFlags);
Boolean CFStringHasPrefix(CFStringRef, CFStringRef);
void CFStringAppend(CFMutableStringRef, CFStringRef);
void CFStringAppendFormat(CFMutableStringRef, CFDictionaryRef, CFStringRef, ...);
CFArrayRef CFStringCreateArrayBySeparatingStrings(CFAllocatorRef, CFStringRef, CFStringRef);
CFStringRef CFStringCreateWithSubstring(CFAllocatorRef, CFStringRef, CFRange);
int32_t CFStringGetIntValue(CFStringRef);

CFArrayRef CFArrayCreate(CFAllocatorRef, const void **, CFIndex, const CFArrayCallBacks *);
CFMutableArrayRef CFArrayCreateMutable(CFAllocatorRef, CFIndex, const CFArrayCallBacks *);
CFIndex CFArrayGetCount(CFArrayRef);
const void *CFArrayGetValueAtIndex(CFArrayRef, CFIndex);
void CFArrayAppendValue(CFMutableArrayRef, const void *);
void CFArrayInsertValueAtIndex(CFMutableArrayRef, CFIndex, const void *);
CFIndex CFArrayGetFirstIndexOfValue(CFArrayRef, CFRange, const void *);
void CFArraySortValues(CFMutableArrayRef, CFRange, CFComparisonResult (*)(const void *, const void *, void *), void *);

CFDictionaryRef CFDictionaryCreate(CFAllocatorRef, const void **, const void **, CFIndex,
                                   const CFDictionaryKeyCallBacks *, const CFDictionaryValueCallBacks *);
CFMutableDictionaryRef CFDictionaryCreateMutable(CFAllocatorRef, CFIndex, const CFDictionaryKeyCallBacks *,
                                                 const CFDictionaryValueCallBacks *);
CFIndex CFDictionaryGetCount(CFDictionaryRef);
const void *CFDictionaryGetValue(CFDictionaryRef, const void *);
void CFDictionarySetValue(CFMutableDictionaryRef, const void *, const void *);
void CFDictionaryRemoveValue(CFMutableDictionaryRef, const void *);

CFNumberRef CFNumberCreate(CFAllocatorRef, CFIndex, const void *);
Boolean CFNumberGetValue(CFNumberRef, CFIndex, void *);
Boolean CFBooleanGetValue(CFBooleanRef);

CFDataRef CFDataCreate(CFAllocatorRef, const uint8_t *, CFIndex);
CFIndex CFDataGetLength(CFDataRef);
const uint8_t *CFDataGetBytePtr(CFDataRef);

CFURLRef CFURLCreateWithFileSystemPath(CFAllocatorRef, CFStringRef, CFIndex, Boolean);
CFURLRef CFURLCreateWithString(CFAllocatorRef, CFStringRef, CFURLRef);
CFStringRef CFURLCopyLastPathComponent(CFURLRef);
CFStringRef CFURLCopyPathExtension(CFURLRef);
CFStringRef CFURLCopyHostName(CFURLRef);
CFStringRef CFURLCopyFileSystemPath(CFURLRef, CFIndex);
CFURLRef CFURLCreateCopyAppendingPathComponent(CFAllocatorRef, CFURLRef, CFStringRef, Boolean);
CFURLRef CFURLCreateCopyDeletingLastPathComponent(CFAllocatorRef, CFURLRef);
Boolean CFURLGetFileSystemRepresentation(CFURLRef, Boolean, uint8_t *, CFIndex);

CFUUIDRef CFUUIDCreateFromString(CFAllocatorRef, CFStringRef);
CFStringRef CFUUIDCreateString(CFAllocatorRef, CFUUIDRef);
CFUUIDBytes CFUUIDGetUUIDBytes(CFUUIDRef);

CFAbsoluteTime CFAbsoluteTimeGetCurrent(void);

CFPropertyListRef CFPreferencesCopyAppValue(CFStringRef, CFStringRef);
void CFPreferencesSetAppValue(CFStringRef, CFPropertyListRef, CFStringRef);
Boolean CFPreferencesAppSynchronize(CFStringRef);

CFDataRef CFPropertyListCreateData(CFAllocatorRef, CFPropertyListRef, CFIndex, CFOptionFlags, void *);
CFPropertyListRef CFPropertyListCreateWithData(CFAllocatorRef, CFDataRef, CFOptionFlags, CFIndex *, void *);

CFRunLoopRef CFRunLoopGetCurrent(void);
void CFRunLoopRun(void);
void CFRunLoopStop(CFRunLoopRef);
CFRunLoopTimerRef CFRunLoopTimerCreate(CFAllocatorRef, CFAbsoluteTime, CFTimeInterval, CFOptionFlags, CFIndex,
                                       CFRunLoopTimerCallBack, CFRunLoopTimerContext *);
void CFRunLoopAddTimer(CFRunLoopRef, CFRunLoopTimerRef, CFRunLoopMode);
void CFRunLoopTimerInvalidate(CFRunLoopTimerRef);
void CFRunLoopPerformBlock(CFRunLoopRef, CFTypeRef, void (^)(void));

CFNotificationCenterRef CFNotificationCenterGetLocalCenter(void);
void CFNotificationCenterAddObserver(CFNotificationCenterRef, const void *, CFNotificationCallback, CFStringRef,
                                     const void *, CFIndex);
void CFNotificationCenterPostNotification(CFNotificationCenterRef, CFNotificationName, const void *,
                                          CFDictionaryRef, Boolean);

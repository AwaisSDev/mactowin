/* CoreFoundation through its C API: strings, arrays and dictionaries (with and without object
 * callbacks), numbers, booleans, data, URLs, UUIDs, preferences, property lists, run-loop timers and
 * blocks, and the local notification center. */
#include <stdio.h>
#include <string.h>
#include "CoreFoundationMini.h"

static void show(const char *label, CFStringRef s) {
    char buf[256];
    if (!s || !CFStringGetCString(s, buf, sizeof buf, kCFStringEncodingUTF8)) strcpy(buf, "(null)");
    printf("%s%s\n", label, buf);
}

static CFComparisonResult by_value(const void *a, const void *b, void *ctx) {
    long x = (long)a, y = (long)b;
    return x < y ? -1 : x > y ? 1 : 0;
}

static int ticks;
static void tick(CFRunLoopTimerRef timer, void *info) {
    ticks++;
    printf("timer tick %d (%s)\n", ticks, (const char *)info);
    if (ticks == 2) {
        CFRunLoopTimerInvalidate(timer);
        CFRunLoopStop(CFRunLoopGetCurrent());
    }
}

static void noted(CFNotificationCenterRef center, void *observer, CFNotificationName name, const void *object,
                  CFDictionaryRef info) {
    show("notification: ", name);
    printf("observer %s, value %ld\n", (const char *)observer,
           (long)CFStringGetIntValue((CFStringRef)CFDictionaryGetValue(info, CFSTR("n"))));
}

int main(void) {
    /* strings */
    CFStringRef s = CFStringCreateWithFormat(NULL, NULL, CFSTR("%@ has %d items, %.1f%%"), CFSTR("cart"), 3, 42.5);
    show("format: ", s);
    CFMutableStringRef m = CFStringCreateMutable(NULL, 0);
    CFStringAppend(m, CFSTR("caf\u00e9"));
    CFStringAppendFormat(m, NULL, CFSTR(" #%ld"), 7L);
    show("mutable: ", m);
    printf("length %ld, compare %ld %ld, numeric %ld\n", (long)CFStringGetLength(m),
           (long)CFStringCompare(CFSTR("Apple"), CFSTR("apple"), 0),
           (long)CFStringCompare(CFSTR("Apple"), CFSTR("apple"), kCFCompareCaseInsensitive),
           (long)CFStringCompare(CFSTR("file10"), CFSTR("file9"), kCFCompareNumerically));
    CFRange r = CFStringFind(CFSTR("hello world"), CFSTR("world"), 0);
    CFArrayRef parts = CFStringCreateArrayBySeparatingStrings(NULL, CFSTR("a,b,c"), CFSTR(","));
    printf("find %ld+%ld, prefix %d, parts %ld\n", (long)r.location, (long)r.length,
           CFStringHasPrefix(CFSTR("maclayer"), CFSTR("mac")), (long)CFArrayGetCount(parts));
    show("substring: ", CFStringCreateWithSubstring(NULL, CFSTR("hello world"), (CFRange){6, 5}));

    /* arrays: of objects, and of raw values (NULL callbacks) */
    const void *objs[] = {CFSTR("x"), CFSTR("y")};
    CFArrayRef arr = CFArrayCreate(NULL, objs, 2, &kCFTypeArrayCallBacks);
    CFMutableArrayRef raw = CFArrayCreateMutable(NULL, 0, NULL);
    CFArrayAppendValue(raw, (void *)30);
    CFArrayAppendValue(raw, (void *)10);
    CFArrayInsertValueAtIndex(raw, 1, (void *)20);
    CFArraySortValues(raw, (CFRange){0, 3}, by_value, NULL);
    printf("objects %ld, index of y %ld, raw %ld %ld %ld, index of 20 %ld\n", (long)CFArrayGetCount(arr),
           (long)CFArrayGetFirstIndexOfValue(arr, (CFRange){0, 2}, CFSTR("y")),
           (long)CFArrayGetValueAtIndex(raw, 0), (long)CFArrayGetValueAtIndex(raw, 1),
           (long)CFArrayGetValueAtIndex(raw, 2), (long)CFArrayGetFirstIndexOfValue(raw, (CFRange){0, 3}, (void *)20));

    /* dictionaries, numbers, booleans */
    int32_t seven = 7;
    double pi = 3.25;
    CFNumberRef n7 = CFNumberCreate(NULL, kCFNumberSInt32Type, &seven);
    CFNumberRef npi = CFNumberCreate(NULL, kCFNumberDoubleType, &pi);
    CFMutableDictionaryRef d = CFDictionaryCreateMutable(NULL, 0, &kCFTypeDictionaryKeyCallBacks,
                                                         &kCFTypeDictionaryValueCallBacks);
    CFDictionarySetValue(d, CFSTR("seven"), n7);
    CFDictionarySetValue(d, CFSTR("pi"), npi);
    CFDictionarySetValue(d, CFSTR("yes"), kCFBooleanTrue);
    CFDictionarySetValue(d, CFSTR("gone"), kCFBooleanFalse);
    CFDictionaryRemoveValue(d, CFSTR("gone"));
    int64_t got = 0;
    double gotpi = 0;
    CFNumberGetValue((CFNumberRef)CFDictionaryGetValue(d, CFSTR("seven")), kCFNumberSInt64Type, &got);
    CFNumberGetValue((CFNumberRef)CFDictionaryGetValue(d, CFSTR("pi")), kCFNumberDoubleType, &gotpi);
    printf("dict %ld: seven %lld pi %.2f yes %d, types %d %d %d\n", (long)CFDictionaryGetCount(d), (long long)got,
           gotpi, CFBooleanGetValue((CFBooleanRef)CFDictionaryGetValue(d, CFSTR("yes"))),
           CFGetTypeID(n7) == CFNumberGetTypeID(), CFGetTypeID(kCFBooleanTrue) == CFBooleanGetTypeID(),
           CFGetTypeID(d) == CFDictionaryGetTypeID());
    CFMutableDictionaryRef rawd = CFDictionaryCreateMutable(NULL, 0, NULL, NULL);
    CFDictionarySetValue(rawd, (void *)1, (void *)100);
    CFDictionarySetValue(rawd, (void *)2, (void *)200);
    printf("raw dict %ld: 2 -> %ld\n", (long)CFDictionaryGetCount(rawd), (long)CFDictionaryGetValue(rawd, (void *)2));

    /* data, URLs, UUIDs */
    CFDataRef data = CFDataCreate(NULL, (const uint8_t *)"bytes!", 6);
    printf("data %ld '%.6s'\n", (long)CFDataGetLength(data), (const char *)CFDataGetBytePtr(data));
    CFURLRef u = CFURLCreateWithFileSystemPath(NULL, CFSTR("/Users/ann/notes.txt"), kCFURLPOSIXPathStyle, 0);
    show("last component: ", CFURLCopyLastPathComponent(u));
    show("extension: ", CFURLCopyPathExtension(u));
    CFURLRef dir = CFURLCreateCopyDeletingLastPathComponent(NULL, u);
    CFURLRef sib = CFURLCreateCopyAppendingPathComponent(NULL, dir, CFSTR("todo list.md"), 0);
    char fs[256];
    CFURLGetFileSystemRepresentation(sib, 1, (uint8_t *)fs, sizeof fs);
    printf("sibling %s\n", fs);
    show("host: ", CFURLCopyHostName(CFURLCreateWithString(NULL, CFSTR("https://example.org/a?b=1"), NULL)));
    CFUUIDRef uuid = CFUUIDCreateFromString(NULL, CFSTR("68753a44-4d6f-1226-9c60-0050e4c00067"));
    CFUUIDBytes ub = CFUUIDGetUUIDBytes(uuid);
    show("uuid: ", CFUUIDCreateString(NULL, uuid));
    printf("uuid bytes %02x %02x .. %02x\n", ub.b[0], ub.b[1], ub.b[15]);

    /* preferences and property lists */
    CFPreferencesSetAppValue(CFSTR("cftest.count"), n7, kCFPreferencesCurrentApplication);
    CFPreferencesAppSynchronize(kCFPreferencesCurrentApplication);
    CFNumberRef back = CFPreferencesCopyAppValue(CFSTR("cftest.count"), kCFPreferencesCurrentApplication);
    int32_t b = 0;
    CFNumberGetValue(back, kCFNumberSInt32Type, &b);
    CFDataRef xml = CFPropertyListCreateData(NULL, d, kCFPropertyListXMLFormat_v1_0, 0, NULL);
    CFIndex fmt = 0;
    CFDictionaryRef round = CFPropertyListCreateWithData(NULL, xml, kCFPropertyListImmutable, &fmt, NULL);
    printf("prefs %d, plist format %ld equal %d\n", b, (long)fmt, CFEqual(round, d));
    CFPreferencesSetAppValue(CFSTR("cftest.count"), NULL, kCFPreferencesCurrentApplication);

    /* notifications and the run loop */
    CFNotificationCenterAddObserver(CFNotificationCenterGetLocalCenter(), "watcher", noted, CFSTR("Ping"), NULL, 0);
    const void *k[] = {CFSTR("n")}, *v[] = {CFSTR("42")};
    CFNotificationCenterPostNotification(CFNotificationCenterGetLocalCenter(), CFSTR("Ping"), NULL,
                                         CFDictionaryCreate(NULL, k, v, 1, &kCFTypeDictionaryKeyCallBacks,
                                                            &kCFTypeDictionaryValueCallBacks), 1);
    CFRunLoopPerformBlock(CFRunLoopGetCurrent(), kCFRunLoopDefaultMode, ^{ printf("block ran\n"); });
    CFRunLoopTimerContext ctx = {0, "ctx", NULL, NULL, NULL};
    CFRunLoopTimerRef t = CFRunLoopTimerCreate(NULL, CFAbsoluteTimeGetCurrent() + 0.05, 0.05, 0, 0, tick, &ctx);
    CFRunLoopAddTimer(CFRunLoopGetCurrent(), t, kCFRunLoopDefaultMode);
    CFRunLoopRun();
    printf("run loop done after %d ticks\n", ticks);
    return 0;
}

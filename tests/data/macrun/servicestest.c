/* Core Foundation's streams, CFNetwork's HTTP messages, Apple event descriptors and Launch Services, from C.
   argv[1]: a folder to write in. */
#include <stdio.h>
#include <string.h>
#include "CoreFoundationMini.h"

extern void *CFReadStreamCreateWithFile(void *, CFURLRef), *CFWriteStreamCreateWithFile(void *, CFURLRef);
extern Boolean CFReadStreamOpen(void *), CFWriteStreamOpen(void *);
extern void CFReadStreamClose(void *), CFWriteStreamClose(void *);
extern CFIndex CFReadStreamRead(void *, void *, CFIndex), CFWriteStreamWrite(void *, const void *, CFIndex);
extern CFIndex CFReadStreamGetStatus(void *);
extern Boolean CFReadStreamSetClient(void *, unsigned long, void (*)(void *, unsigned long, void *), void *);
extern void CFReadStreamScheduleWithRunLoop(void *, void *, CFStringRef);
extern int CFRunLoopRunInMode(CFStringRef, double, Boolean);
extern CFURLRef CFURLCreateFromFileSystemRepresentation(void *, const void *, CFIndex, Boolean);

extern void *CFHTTPMessageCreateEmpty(void *, Boolean);
extern Boolean CFHTTPMessageAppendBytes(void *, const void *, CFIndex), CFHTTPMessageIsHeaderComplete(void *);
extern CFIndex CFHTTPMessageGetResponseStatusCode(void *);
extern CFStringRef CFHTTPMessageCopyHeaderFieldValue(void *, CFStringRef), CFHTTPMessageCopyResponseStatusLine(void *);

typedef struct { unsigned type; void *data; } AEDesc;
extern int AECreateDesc(unsigned, const void *, long, AEDesc *), AECreateList(void *, long, Boolean, AEDesc *);
extern int AEPutDesc(AEDesc *, long, const AEDesc *), AEPutPtr(AEDesc *, long, unsigned, const void *, long);
extern int AECountItems(const AEDesc *, long *), AEDisposeDesc(AEDesc *);
extern int AEGetNthPtr(const AEDesc *, long, unsigned, unsigned *, unsigned *, void *, long, long *);
extern int AECoerceDesc(const AEDesc *, unsigned, AEDesc *);

typedef struct { double m[16]; } CATransform3D;
extern CATransform3D CATransform3DMakeScale(double, double, double), CATransform3DMakeTranslation(double, double, double);
extern CATransform3D CATransform3DConcat(CATransform3D, CATransform3D);

typedef struct { unsigned flags, type, creator; CFStringRef extension; } ItemInfo;
extern int LSCopyItemInfoForURL(CFURLRef, unsigned, ItemInfo *), LSCopyKindStringForURL(CFURLRef, CFStringRef *);

static const char *text(CFStringRef s) {
    static char b[4][200];
    static int i;
    char *p = b[i++ & 3];
    if (!s || !CFStringGetCString(s, p, 200, 0x08000100)) return "(none)";
    return p;
}

static void event(void *stream, unsigned long what, void *info) {
    char b[64];
    if (what == 2) {
        CFIndex n = CFReadStreamRead(stream, b, sizeof b);
        printf("client %s read %ld\n", (char *)info, (long)n);
    } else
        printf("client %s event %lu\n", (char *)info, what);
}

int main(int argc, char **argv) {
    char path[600];
    snprintf(path, sizeof path, "%s/note.txt", argv[1]);
    CFURLRef url = CFURLCreateFromFileSystemRepresentation(0, path, strlen(path), 0);
    void *w = CFWriteStreamCreateWithFile(0, url);
    printf("open %d", CFWriteStreamOpen(w));
    printf(" wrote %ld\n", (long)CFWriteStreamWrite(w, "hello streams", 13));
    CFWriteStreamClose(w);

    char b[64] = {0};
    void *r = CFReadStreamCreateWithFile(0, url);
    CFReadStreamOpen(r);
    CFIndex n = CFReadStreamRead(r, b, 5);
    printf("%ld %s", (long)n, b);
    printf(", then %ld", (long)CFReadStreamRead(r, b, 63));
    printf(", then %ld\n", (long)CFReadStreamRead(r, b, 63));
    CFReadStreamClose(r);
    struct { long version; void *info, *retain, *release, *describe; } context = {0, "one", 0, 0, 0};
    r = CFReadStreamCreateWithFile(0, url);
    CFReadStreamSetClient(r, 1 | 2 | 16, event, &context);
    CFReadStreamScheduleWithRunLoop(r, CFRunLoopGetCurrent(), kCFRunLoopDefaultMode);
    CFReadStreamOpen(r);
    CFRunLoopRunInMode(kCFRunLoopDefaultMode, 0.3, 0);

    void *m = CFHTTPMessageCreateEmpty(0, 0);
    const char *head = "HTTP/1.1 206 Partial Content\r\nContent-Length: 7\r\n";
    CFHTTPMessageAppendBytes(m, head, strlen(head));
    printf("complete %d", CFHTTPMessageIsHeaderComplete(m));
    CFHTTPMessageAppendBytes(m, "\r\nab", 4);
    printf(" %d %ld %s [%s]\n", CFHTTPMessageIsHeaderComplete(m), (long)CFHTTPMessageGetResponseStatusCode(m),
           text(CFHTTPMessageCopyHeaderFieldValue(m, CFSTR("content-length"))), text(CFHTTPMessageCopyResponseStatusLine(m)));

    AEDesc list, item, number;
    int value = 41;
    AECreateList(0, 0, 0, &list);
    AEPutPtr(&list, 0, 'long', &value, 4);
    AECreateDesc('utf8', "17", 2, &item);
    AEPutDesc(&list, 0, &item);
    long count = 0, size = 0;
    unsigned kind = 0;
    AECountItems(&list, &count);
    value = 0;
    int err = AEGetNthPtr(&list, 2, 'long', 0, &kind, &value, 4, &size);
    printf("list %ld: %d %d %d %ld", count, err, kind == 'long', value, size);
    printf(", missing %d", AEGetNthPtr(&list, 3, 'long', 0, &kind, &value, 4, &size));
    printf(", coerced %d", AECoerceDesc(&item, 'doub', &number));
    printf(" %d\n", number.type == 'doub');
    AEDisposeDesc(&list), AEDisposeDesc(&item), AEDisposeDesc(&number);

    CATransform3D t = CATransform3DConcat(CATransform3DMakeScale(2, 3, 4), CATransform3DMakeTranslation(5, 6, 7));
    printf("%g %g %g %g %g %g %g\n", t.m[0], t.m[5], t.m[10], t.m[12], t.m[13], t.m[14], t.m[15]);

    ItemInfo info;
    CFStringRef what = 0;
    printf("info %d", LSCopyItemInfoForURL(url, 1, &info));
    LSCopyKindStringForURL(url, &what);
    printf(" %d %s, %s\n", info.flags & 0xB, text(info.extension), text(what));
    return 0;
}

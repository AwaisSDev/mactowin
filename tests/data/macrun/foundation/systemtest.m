// System services: uniform types, file-system events, processor and loader information, plug-in bundles.
#import "FoundationMini.h"
@interface NSObject (More)
- (Class)class;
@end
@interface NSString (More)
- (NSString *)lastPathComponent;
- (NSString *)stringByAppendingPathComponent:(NSString *)s;
- (BOOL)isEqualToString:(NSString *)s;
@end
@interface NSArray (More)
+ (instancetype)arrayWithObjects:(id const *)o count:(NSUInteger)n;
@end
@interface NSNumber (More)
+ (NSNumber *)numberWithInt:(int)i;
- (NSInteger)compare:(NSNumber *)o;
@end

extern int printf(const char *, ...);
extern char *getenv(const char *);

@interface UTType : NSObject
+ (UTType *)typeWithFilenameExtension:(NSString *)e;
+ (UTType *)typeWithIdentifier:(NSString *)i;
@property (readonly) NSString *identifier, *preferredFilenameExtension, *preferredMIMEType;
- (BOOL)conformsToType:(UTType *)t;
@property (readonly, getter=isDynamic) BOOL dynamic;
@end
extern UTType *const UTTypeImage, *const UTTypePlainText;

typedef struct { const char *name; int cputype, cpusubtype, order; const char *description; } NXArchInfo;
extern const NXArchInfo *NXGetLocalArchInfo(void), *NXGetArchInfoFromCpuType(int, int);
extern int task_info(unsigned task, int flavor, void *out, unsigned *count);
extern unsigned mach_task_self_;
extern int usleep(unsigned);
extern const char *sel_getName(SEL);

typedef void (*Callback)(void *stream, void *info, unsigned long n, void *paths, const unsigned *flags, const unsigned long *ids);
extern void *FSEventStreamCreate(void *alloc, Callback cb, void *context, id paths, unsigned long since, double latency, unsigned flags);
extern unsigned char FSEventStreamStart(void *);
extern void FSEventStreamStop(void *), FSEventStreamFlushSync(void *);

extern void *dispatch_queue_create(const char *, void *);
extern void dispatch_async(void *, void (^)(void)), dispatch_sync(void *, void (^)(void));
extern void *dispatch_semaphore_create(long);
extern long dispatch_semaphore_signal(void *), dispatch_semaphore_wait(void *, unsigned long);

@interface NSBundle (Loading)
+ (NSBundle *)bundleWithPath:(NSString *)p;
+ (NSBundle *)bundleForClass:(Class)c;
- (BOOL)load;
- (BOOL)isLoaded;
- (Class)principalClass;
- (NSString *)bundlePath;
@end
@protocol Plug - (NSString *)hello; @end

static void changed(void *s, void *info, unsigned long n, void *paths, const unsigned *flags, const unsigned long *ids) {
    for (unsigned long i = 0; i < n; i++)
        printf("%s: %s %x\n", (const char *)info, [[[NSString stringWithUTF8String:((char **)paths)[i]] lastPathComponent] UTF8String], flags[i]);
}

int main(int argc, const char **argv) {
    @autoreleasepool {
        for (NSString *e in @[@"png", @"MD", @"swift", @"nobody"]) {
            UTType *t = [UTType typeWithFilenameExtension:e];
            printf("%s: %s image %d text %d dynamic %d ext %s\n", e.UTF8String, t.dynamic ? "-" : t.identifier.UTF8String,
                   [t conformsToType:UTTypeImage], [t conformsToType:UTTypePlainText], t.dynamic,
                   t.preferredFilenameExtension.UTF8String);
        }
        printf("%s %d\n", [UTType typeWithIdentifier:@"public.jpeg"].preferredMIMEType.UTF8String,
               [UTType typeWithIdentifier:@"no.such.type"] == nil);

        const NXArchInfo *a = NXGetLocalArchInfo();
        printf("%s %x %s\n", a->name, a->cputype, NXGetArchInfoFromCpuType(0x01000007, 3)->name);
        struct { unsigned long address, size; int format; } dyld = {0};
        unsigned count = 5;
        int r = task_info(mach_task_self_, 17, &dyld, &count);
        unsigned *infos = (unsigned *)dyld.address;
        const unsigned *header = *(const unsigned **)(dyld.address + 32);
        printf("dyld %d images %d magic %x\n", r, infos[1] > 0, header[0]);
        printf("%s\n", sel_getName(0));

        NSString *dir = [NSString stringWithUTF8String:argv[1]];
        void *context[5] = {0, "event", 0, 0, 0};
        void *stream = FSEventStreamCreate(0, changed, context, @[dir], -1, 0.1, 0x10);
        FSEventStreamStart(stream);
        [@"x" writeToFile:[dir stringByAppendingPathComponent:@"new.txt"] atomically:NO encoding:4 error:0];
        FSEventStreamFlushSync(stream);
        FSEventStreamStop(stream);

        NSBundle *b = [NSBundle bundleWithPath:[NSString stringWithUTF8String:argv[2]]];
        printf("loaded %d\n", b.isLoaded);
        id<Plug> plug = [b.principalClass new];
        printf("%s, loaded %d, its bundle %d\n", [plug hello].UTF8String, b.isLoaded,
               [[NSBundle bundleForClass:[(id)plug class]].bundlePath isEqualToString:b.bundlePath]);

        // threads that want the same queue from inside Foundation's calls
        void *shared = dispatch_queue_create("shared", 0), *done = dispatch_semaphore_create(0);
        __block int sum = 0;
        void (^sort)(void) = ^{
            [@[@3, @1, @2, @5, @4] sortedArrayUsingComparator:^NSInteger(id x, id y) {
                dispatch_sync(shared, ^{ sum++; });
                return [x compare:y];
            }];
        };
        for (int i = 0; i < 4; i++) dispatch_async(dispatch_queue_create("own", 0), ^{ sort(); dispatch_semaphore_signal(done); });
        sort();
        for (int i = 0; i < 4; i++) dispatch_semaphore_wait(done, -1);
        printf("sorted %d\n", sum >= 20);
    }
    return 0;
}

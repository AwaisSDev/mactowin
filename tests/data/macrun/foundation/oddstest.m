/* Many small things bigger programs need: copies, terminfo, processes, glob, media times, pixel buffers, text clusters. */
#import "FoundationMini.h"
typedef __SIZE_TYPE__ size_t;
extern int printf(const char *, ...);
extern int strcmp(const char *, const char *);
extern int getpid(void), getppid(void);
extern int snprintf(char *, size_t, const char *, ...);

@interface NSObject (Odds)
+ (id)allocWithZone:(void *)z;
- (void)setObject:(id)o forKey:(id)k;
- (id)copy;
- (BOOL)isKindOfClass:(Class)c;
+ (id)setWithObject:(id)o;
+ (id)setWithObjects:(id)o, ...;
- (BOOL)containsObject:(id)o;
- (NSUInteger)indexOfObject:(id)o;
+ (id)JSONObjectWithData:(id)d options:(NSUInteger)o error:(id *)e;
- (id)dataUsingEncoding:(NSUInteger)e;
- (id)propertyList;
- (NSUInteger)count;
- (id)description;
- (id)objectForKey:(id)k;
@end
@interface NSArray (Odds)
+ (id)arrayWithObjects:(const id *)o count:(NSUInteger)n;
@end
/* ---- a class whose copies differ from it */
@interface Item : NSObject { @public int dot; }
@end
@implementation Item
- (id)copyWithZone:(void *)z { Item *c = [Item new]; c->dot = dot; return c; }
- (NSUInteger)hash { return 7; }                                  /* as weak as can be */
- (BOOL)isEqual:(id)o { return [(NSObject *)o isKindOfClass:[Item class]] && ((Item *)o)->dot == dot; }
@end
/* a dictionary class of the program's with variables of its own, and a class that makes its objects through super */
@interface NSMutableDictionary (Odds)
- (id)init;
@end
@interface Safe : NSMutableDictionary { id store; int count; }
@end
@implementation Safe
- (id)init { if ((self = [super init])) { store = [NSMutableDictionary new]; count = 0; } return self; }
- (void)setObject:(id)o forKey:(id)k { count++; [(NSMutableDictionary *)store setObject:o forKey:k]; }
- (id)objectForKey:(id)k { return [store objectForKey:k]; }
- (NSUInteger)count { return [store count]; }
- (int)changes { return count; }
@end
static int made;
@interface Counted : NSObject @end
@implementation Counted
+ (id)allocWithZone:(void *)z { made++; return [super allocWithZone:z]; }
@end
static Item *item(int dot) { Item *i = [Item new]; i->dot = dot; return i; }

extern int setupterm(const char *, int, int *), tigetnum(const char *), tigetflag(const char *);
extern char *tigetstr(const char *);
extern int proc_pidinfo(int, int, unsigned long long, void *, int), proc_listallpids(void *, int), proc_name(int, void *, unsigned);
extern int sysctl(int *, unsigned, void *, size_t *, void *, size_t);
typedef struct { size_t count; int matches; size_t offset; int flags; char **paths; void *more[8]; } glob_t;
extern int glob(const char *, int, void *, glob_t *);
extern void globfree(glob_t *);
extern void qsort_b(void *, size_t, size_t, int (^)(const void *, const void *));

typedef struct { long long value; int scale; unsigned flags; long long epoch; } CMTime;
extern CMTime CMTimeMake(long long, int), CMTimeMakeWithSeconds(double, int), CMTimeAdd(CMTime, CMTime), CMTimeSubtract(CMTime, CMTime);
extern CMTime CMTimeConvertScale(CMTime, int, unsigned), CMTimeMultiply(CMTime, int);
extern double CMTimeGetSeconds(CMTime);
extern int CMTimeCompare(CMTime, CMTime);
extern const CMTime kCMTimeInvalid, kCMTimePositiveInfinity;
extern int CVPixelBufferCreate(id, size_t, size_t, unsigned, id, id *);
extern void *CVPixelBufferGetBaseAddress(id);
extern size_t CVPixelBufferGetBytesPerRow(id), CVPixelBufferGetPlaneCount(id), CVPixelBufferGetWidthOfPlane(id, size_t);

typedef struct { long location, length; } Range;
extern Range CFStringGetRangeOfComposedCharactersAtIndex(id, long);
extern id CFXMLCreateStringByUnescapingEntities(id, id, id);
extern int CMBlockBufferCreateWithMemoryBlock(id, void *, size_t, id, void *, size_t, size_t, unsigned, id *);
extern int CMBlockBufferCopyDataBytes(id, size_t, size_t, void *);
extern size_t CMBlockBufferGetDataLength(id);

extern id DASessionCreate(id), DADiskCreateFromVolumePath(id, id, id), DADiskCopyDescription(id);
extern const char *DADiskGetBSDName(id);
extern NSString *const kDADiskDescriptionVolumeKindKey, *const kDADiskDescriptionMediaSizeKey, *const kDADiskDescriptionVolumePathKey;

int main(void) { @autoreleasepool {
    Item *a = item(1), *b = [a copy];
    b->dot = 2;
    printf("copies: %d %d %d\n", a != b, a->dot, b->dot);
    id s1 = [NSSet setWithObjects:item(1), item(2), nil], s2 = [NSSet setWithObjects:item(2), item(1), nil], s3 = [NSSet setWithObjects:item(1), item(3), nil];
    id sets = @[ s3, s1 ];
    printf("sets: %d %lu %d\n", [sets containsObject:s2], [sets indexOfObject:s2], [sets containsObject:[NSSet setWithObject:item(1)]]);
    id lists = @[ @[ item(4) ], @[ item(5), @"x" ] ];
    printf("lists: %d %d\n", [lists containsObject:@[ item(5), @"x" ]], [lists containsObject:@[ item(5), @"y" ]]);
    id json = [NSJSONSerialization JSONObjectWithData:[@"{\"a,]\": [1, 2, ], }" dataUsingEncoding:4] options:0 error:0];
    printf("json: %lu\n", [[json objectForKey:@"a,]"] count]);
    id plist = [@"{ \"~\\UF703\" = ('it\\'s', \"\\101\\n\"); }" propertyList];
    printf("plist: %d %s", [plist objectForKey:@"~\uF703"] != nil, [[(NSArray *)[plist objectForKey:@"~\uF703"] objectAtIndex:1] UTF8String]);

    Safe *safe = [Safe new];
    [safe setObject:@"one" forKey:@"k"];
    [safe setObject:@"two" forKey:@"k"];
    for (int i = 0; i < 3; i++) (void)[Counted new], (void)[[Counted alloc] init];
    printf("subclasses: %lu %d %s %d\n", [safe count], [safe changes], [(NSString *)[safe objectForKey:@"k"] UTF8String], made);

    int err = 9;
    int ok = setupterm("xterm-256color", 1, &err);
    char *up = tigetstr("kcuu1");
    printf("terminfo: %d %d colors %d am %d up ESC%s none %d nothing %d\n", ok, err, tigetnum("colors"), tigetflag("am"), up + 1,
           tigetstr("kf99") == 0, tigetstr("colors") == (char *)-1);
    printf("unknown terminal: %d", setupterm("no-such-terminal", 1, &err));
    printf(" %d\n", err);

    struct { unsigned flags, status, xstatus, pid, ppid, rest[7]; char comm[16], name[32]; unsigned more[6]; unsigned long long at[2]; } info;
    int got = proc_pidinfo(getpid(), 3, 0, &info, sizeof info), pids[4096], found = 0;
    int n = proc_listallpids(pids, sizeof pids);
    for (int i = 0; i < n; i++) found += pids[i] == getpid();
    printf("processes: %d %d %d %s %d\n", got, info.pid == getpid(), info.ppid == getppid(), info.name, found);
    char kinfo[648];
    int mib[4] = { 1, 14, 1, getpid() };
    size_t size = sizeof kinfo;
    printf("sysctl: %d %zu", sysctl(mib, 4, kinfo, &size, 0, 0), size);
    printf(" %d %d %s\n", *(int *)(kinfo + 40) == getpid(), *(int *)(kinfo + 560) == getppid(), kinfo + 243);

    glob_t g = { 0 };
    printf("glob: %d", glob("glob-{b,a}*.txt", 0x80, 0, &g));
    printf(" %zu %s %s %d\n", g.count, g.paths[0], g.paths[1], g.paths[2] == 0);
    globfree(&g);
    printf("no match: %d\n", glob("nothing-*", 0, 0, &g));
    int numbers[5] = { 3, 9, 1, 7, 5 };
    qsort_b(numbers, 5, sizeof(int), ^(const void *x, const void *y) { return *(int *)y - *(int *)x; });
    printf("sorted: %d %d %d %d %d\n", numbers[0], numbers[1], numbers[2], numbers[3], numbers[4]);

    CMTime t = CMTimeAdd(CMTimeMake(1, 3), CMTimeMake(1, 4)), u = CMTimeSubtract(t, CMTimeMakeWithSeconds(1.5, 600));
    printf("times: %lld/%d %.4f %lld/%d %d %d\n", t.value, t.scale, CMTimeGetSeconds(u), CMTimeMultiply(t, 3).value, CMTimeConvertScale(t, 1000, 1).scale,
           CMTimeCompare(t, u), CMTimeCompare(kCMTimePositiveInfinity, t));
    printf("invalid: %u %lld\n", CMTimeAdd(t, kCMTimeInvalid).flags, CMTimeConvertScale(t, 1000, 1).value);
    id pixels = nil, video = nil;
    CVPixelBufferCreate(nil, 10, 4, 'BGRA', nil, &pixels);
    CVPixelBufferCreate(nil, 10, 4, '420v', nil, &video);
    ((char *)CVPixelBufferGetBaseAddress(pixels))[3 * CVPixelBufferGetBytesPerRow(pixels)] = 1;
    printf("pixels: %d %zu %zu\n", CVPixelBufferGetBytesPerRow(pixels) >= 40, CVPixelBufferGetPlaneCount(video), CVPixelBufferGetWidthOfPlane(video, 1));
    char block[] = "sample data", out[8] = "";
    id bb = nil;
    CMBlockBufferCreateWithMemoryBlock(nil, block, 12, nil, 0, 0, 11, 0, &bb);
    printf("block: %zu %d %s\n", CMBlockBufferGetDataLength(bb), CMBlockBufferCopyDataBytes(bb, 7, 4, out), out);

    NSString *text = @"ae\u0301\U0001F468\u200D\U0001F469z";
    Range r1 = CFStringGetRangeOfComposedCharactersAtIndex(text, 2), r2 = CFStringGetRangeOfComposedCharactersAtIndex(text, 5);
    printf("clusters: %ld+%ld %ld+%ld\n", r1.location, r1.length, r2.location, r2.length);
    id disk = DADiskCreateFromVolumePath(nil, DASessionCreate(nil), [NSURL fileURLWithPath:@"/"]);
    NSDictionary *about = DADiskCopyDescription(disk);
    NSString *kind = [about objectForKey:kDADiskDescriptionVolumeKindKey], *bytes = [about objectForKey:kDADiskDescriptionMediaSizeKey];
    printf("disk: %s %s %d %d\n", DADiskGetBSDName(disk), [kind UTF8String], [[bytes description] length] > 6,
           [about objectForKey:kDADiskDescriptionVolumePathKey] != nil);
    printf("entities: %s\n", [CFXMLCreateStringByUnescapingEntities(nil, @"&lt;b&gt; &#65;&#x42; &amp;none;", nil) UTF8String]);
} return 0; }

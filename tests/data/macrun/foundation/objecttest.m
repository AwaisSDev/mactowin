/* NSInvocation and message forwarding (NSProxy, undo), swizzling mactowin's own methods, NSTask with
 * pipes, file handles and streams, NSUUID, NSURLComponents, NSIndexPath, NSProgress, NSMutableString
 * editing, and value objects as dictionary keys. */
#import "FoundationMini.h"

#define NULL ((void *)0)
static inline NSRange NSMakeRange(NSUInteger l, NSUInteger n) { NSRange r = {l, n}; return r; }
extern NSString *NSTemporaryDirectory(void);
typedef struct { double x, y; } Pt;
typedef struct { double a, b, c, d, e; } Five;
@class NSMethodSignature, NSInvocation, NSFileHandle;
extern void *objc_getClass(const char *);
typedef id (*IMP)(id, SEL, ...);
extern void *class_getInstanceMethod(id, SEL);
extern IMP method_setImplementation(void *, IMP);
extern void method_exchangeImplementations(void *, void *);

@interface NSObject (More)
- (NSMethodSignature *)methodSignatureForSelector:(SEL)s;
- (IMP)methodForSelector:(SEL)s;
+ (id)alloc;
- (NSString *)className;
@end
@interface NSMethodSignature : NSObject
@property (readonly) NSUInteger numberOfArguments;
- (const char *)getArgumentTypeAtIndex:(NSUInteger)i;
@property (readonly) const char *methodReturnType;
@end
@interface NSInvocation : NSObject
+ (instancetype)invocationWithMethodSignature:(NSMethodSignature *)s;
@property SEL selector;
@property (assign) id target;
- (void)setArgument:(void *)p atIndex:(NSInteger)i;
- (void)getArgument:(void *)p atIndex:(NSInteger)i;
- (void)getReturnValue:(void *)p;
- (void)setReturnValue:(void *)p;
- (void)invoke; - (void)invokeWithTarget:(id)t;
@end
@interface NSProxy { Class isa; }
+ (id)alloc;
- (void)forwardInvocation:(NSInvocation *)i;
- (NSMethodSignature *)methodSignatureForSelector:(SEL)s;
@end
@interface NSUndoManager : NSObject
- (id)prepareWithInvocationTarget:(id)t;
- (void)undo; - (void)redo; @property (readonly) BOOL canUndo;
- (void)beginUndoGrouping; - (void)endUndoGrouping;
@end
@interface NSFileHandle : NSObject
- (NSData *)readDataToEndOfFile; - (void)writeData:(NSData *)d; - (void)closeFile;
- (NSData *)readDataOfLength:(NSUInteger)n; - (unsigned long long)seekToEndOfFile; - (void)seekToFileOffset:(unsigned long long)o;
+ (instancetype)fileHandleForUpdatingAtPath:(NSString *)p;
@end
@interface NSPipe : NSObject
+ (instancetype)pipe;
@property (readonly) NSFileHandle *fileHandleForReading, *fileHandleForWriting;
@end
@interface NSTask : NSObject
@property (copy) NSString *launchPath, *currentDirectoryPath; @property (copy) NSArray *arguments; @property (copy) NSDictionary *environment;
@property (strong) id standardInput, standardOutput, standardError;
@property (copy) void (^terminationHandler)(NSTask *);
- (void)launch; - (BOOL)launchAndReturnError:(NSError **)e; - (void)waitUntilExit; @property (readonly) int terminationStatus; @property (readonly) BOOL isRunning;
@end
@interface NSOutputStream : NSObject
+ (instancetype)outputStreamToMemory; - (void)open; - (void)close; - (NSInteger)write:(const void *)p maxLength:(NSUInteger)n; - (id)propertyForKey:(NSString *)k;
@end
@interface NSInputStream : NSObject
+ (instancetype)inputStreamWithData:(NSData *)d; - (void)open; - (BOOL)hasBytesAvailable; - (NSInteger)read:(void *)p maxLength:(NSUInteger)n; @property (readonly) NSUInteger streamStatus;
@end
@interface NSUUID : NSObject
+ (instancetype)UUID; - (instancetype)initWithUUIDString:(NSString *)s; @property (readonly) NSString *UUIDString; - (void)getUUIDBytes:(unsigned char *)b;
@end
@interface NSURLQueryItem : NSObject
+ (instancetype)queryItemWithName:(NSString *)n value:(NSString *)v; @property (readonly) NSString *name, *value;
@end
@interface NSURLComponents : NSObject
+ (instancetype)componentsWithString:(NSString *)s; @property (copy) NSString *scheme, *host, *path, *query, *percentEncodedQuery; @property (copy) NSNumber *port;
@property (copy) NSArray *queryItems; @property (readonly) NSURL *URL; @property (readonly) NSString *string;
@end
@interface NSIndexPath : NSObject
+ (instancetype)indexPathForItem:(NSInteger)i inSection:(NSInteger)s; @property (readonly) NSInteger item, section;
@end
@interface NSProgress : NSObject
+ (instancetype)progressWithTotalUnitCount:(long long)n; @property long long completedUnitCount; @property (readonly) double fractionCompleted;
- (void)addChild:(NSProgress *)p withPendingUnitCount:(long long)n;
@end
@interface NSString (More)
- (NSString *)stringByAppendingString:(NSString *)s; - (NSString *)uppercaseString;
- (instancetype)initWithData:(NSData *)d encoding:(NSUInteger)e; - (Class)class;
@end
@interface NSMutableString : NSString
- (void)appendString:(NSString *)s;
+ (instancetype)stringWithCapacity:(NSUInteger)n;
- (void)replaceCharactersInRange:(NSRange)r withString:(NSString *)s; - (void)insertString:(NSString *)s atIndex:(NSUInteger)i;
- (void)deleteCharactersInRange:(NSRange)r; - (NSUInteger)replaceOccurrencesOfString:(NSString *)a withString:(NSString *)b options:(NSUInteger)o range:(NSRange)r;
@end
@interface NSArray (Literal)
+ (instancetype)arrayWithObjects:(const id [])objects count:(NSUInteger)n;
- (id)objectAtIndexedSubscript:(NSUInteger)i;
@end
@interface NSMutableDictionary (More)
- (void)setObject:(id)o forKeyedSubscript:(id)k; - (id)objectForKeyedSubscript:(id)k;
@end
@interface NSNumber (More)
+ (NSNumber *)numberWithInt:(int)i; - (int)intValue;
@end
@interface NSDictionary (Literal)
+ (instancetype)dictionaryWithObjects:(const id [])o forKeys:(const id [])k count:(NSUInteger)n;
@end

@interface Calc : NSObject @property int total; @end
@implementation Calc
- (double)scale:(Pt)p by:(float)f plus:(int)n { return (p.x + p.y) * f + n; }
- (Five)five:(double)d { return (Five){d, d + 1, d + 2, d + 3, d + 4}; }
- (NSRange)range:(NSRange)r shift:(NSInteger)n { return NSMakeRange(r.location + n, r.length); }
- (void)add:(int)n manager:(NSUndoManager *)m {
    [[m prepareWithInvocationTarget:self] add:-n manager:m];
    self.total += n;
}
- (long)many:(long)a b:(long)b c:(long)c d:(long)d e:(long)e f:(long)f g:(char)g h:(short)h { return a + b*2 + c*3 + d*4 + e*5 + f*6 + g*7 + h*8; }
@end

/* forwards everything to a target, counting */
@interface Spy : NSProxy { @public id _target; int _count; } @end
@implementation Spy
- (NSMethodSignature *)methodSignatureForSelector:(SEL)s { return [_target methodSignatureForSelector:s]; }
- (void)forwardInvocation:(NSInvocation *)i { _count++; [i invokeWithTarget:_target]; }
@end

/* a class with its own equality */
@interface Key : NSObject @property int v; @end
@implementation Key
- (BOOL)isEqual:(id)o { return [o v] == self.v; }
- (NSUInteger)hash { return self.v % 7; }
- (id)copyWithZone:(void *)z { return self; }
@end

static IMP original_upper;
static id loud(id self, SEL _cmd) { return [original_upper(self, _cmd) stringByAppendingString:@"!"]; }

static const char *text(NSData *d) { return [[[NSString alloc] initWithData:d encoding:4] UTF8String]; }

int main(int argc, char **argv) {
    @autoreleasepool {
        Calc *c = [Calc new];
        NSMethodSignature *sig = [c methodSignatureForSelector:@selector(scale:by:plus:)];
        printf("signature %s %lu %s\n", sig.methodReturnType, (unsigned long)sig.numberOfArguments, [sig getArgumentTypeAtIndex:3]);
        NSInvocation *inv = [NSInvocation invocationWithMethodSignature:sig];
        Pt p = {1.5, 2.5}; float f = 2; int n = 3; double out = 0;
        inv.target = c; inv.selector = @selector(scale:by:plus:);
        [inv setArgument:&p atIndex:2]; [inv setArgument:&f atIndex:3]; [inv setArgument:&n atIndex:4];
        [inv invoke]; [inv getReturnValue:&out];
        printf("invoked %.1f\n", out);

        Spy *s = [Spy alloc]; s->_target = c;
        Calc *spied = (Calc *)s;
        Five five = [spied five:1];
        NSRange r = [spied range:NSMakeRange(4, 2) shift:3];
        long many = [spied many:1 b:2 c:3 d:4 e:5 f:6 g:-7 h:8];
        printf("forwarded %.1f, %.0f..%.0f, %lu+%lu, %ld, %d messages\n", [spied scale:p by:f plus:1], five.a, five.e,
               (unsigned long)r.location, (unsigned long)r.length, many, s->_count);

        NSUndoManager *m = [NSUndoManager new];
        [m beginUndoGrouping]; [c add:5 manager:m]; [m endUndoGrouping];
        [m beginUndoGrouping]; [c add:7 manager:m]; [m endUndoGrouping];
        int before = c.total; [m undo]; int once = c.total; [m undo]; int twice = c.total; [m redo];
        printf("undo %d %d %d, redo %d\n", before, once, twice, c.total);

        void *upper = class_getInstanceMethod([@"" class], @selector(uppercaseString));
        original_upper = method_setImplementation(upper, (IMP)loud);
        NSString *shout = [@"hey" uppercaseString];
        method_setImplementation(upper, original_upper);
        printf("swizzled %s, back %s\n", [shout UTF8String], [[@"hey" uppercaseString] UTF8String]);

        if (argc == 1) {          /* (Windows has no /bin/sh) */
        NSTask *t = [NSTask new]; NSPipe *in = [NSPipe pipe], *got = [NSPipe pipe];
        t.launchPath = @"/bin/sh"; t.arguments = @[@"-c", @"read line; echo \"got $line in $PLACE\"; exit 3"];
        t.standardInput = in; t.standardOutput = got; t.environment = @{@"PLACE": @"here", @"PATH": @"/usr/bin:/bin"};
        [t launch];
        [in.fileHandleForWriting writeData:[@"mail\n" dataUsingEncoding:4]]; [in.fileHandleForWriting closeFile];
        NSData *said = [got.fileHandleForReading readDataToEndOfFile];
        [t waitUntilExit];
        printf("task: %sstatus %d running %d\n", text(said), t.terminationStatus, t.isRunning);
        }
        NSTask *bad = [NSTask new]; bad.launchPath = @"/no/such/tool"; NSError *e = nil;
        printf("missing tool: %d %s\n", [bad launchAndReturnError:&e], e ? "error" : "no error");

        NSString *path = [NSTemporaryDirectory() stringByAppendingPathComponent:@"mactowin-objecttest.txt"];
        [@"0123456789" writeToFile:path atomically:YES encoding:4 error:NULL];
        NSFileHandle *h = [NSFileHandle fileHandleForUpdatingAtPath:path];
        unsigned long long end = [h seekToEndOfFile]; [h writeData:[@"ab" dataUsingEncoding:4]]; [h seekToFileOffset:8];
        printf("handle %llu %s\n", end, text([h readDataOfLength:3])); [h closeFile];
        [[NSFileManager defaultManager] removeItemAtPath:path error:NULL];

        NSOutputStream *os = [NSOutputStream outputStreamToMemory]; [os open]; [os write:"stream" maxLength:6]; [os write:"ed" maxLength:2];
        NSInputStream *is = [NSInputStream inputStreamWithData:[os propertyForKey:@"NSStreamDataWrittenToMemoryStreamKey"]];
        char buf[5] = {0}; [is open]; NSInteger r1 = [is read:buf maxLength:4]; NSInteger r2 = 0, k; char rest[9];
        while ((k = [is read:rest maxLength:3]) > 0) r2 += k;
        printf("streams %s %ld %ld status %lu\n", buf, (long)r1, (long)r2, (unsigned long)is.streamStatus);

        NSUUID *u = [[NSUUID alloc] initWithUUIDString:@"e621e1f8-c36c-495a-93fc-0c247a3e6e5f"]; unsigned char ub[16]; [u getUUIDBytes:ub];
        printf("uuid %s %02x %d %d\n", [u.UUIDString UTF8String], ub[15], [[NSUUID UUID] isEqual:[NSUUID UUID]],
               [[NSUUID alloc] initWithUUIDString:@"nope"] == nil);

        NSURLComponents *uc = [NSURLComponents componentsWithString:@"https://me@example.com:8080/a%20b?x=1&y=a%26b#top"];
        printf("components %s %s %d %s\n", [uc.host UTF8String], [uc.path UTF8String], [uc.port intValue], [[uc.queryItems[1] value] UTF8String]);
        uc.path = @"/new path"; uc.port = nil; uc.queryItems = @[[NSURLQueryItem queryItemWithName:@"q" value:@"1&2 é"]];
        printf("built %s\n", [uc.string UTF8String]);

        NSProgress *whole = [NSProgress progressWithTotalUnitCount:10], *part = [NSProgress progressWithTotalUnitCount:4];
        [whole addChild:part withPendingUnitCount:5]; whole.completedUnitCount = 2; part.completedUnitCount = 2;
        printf("progress %.2f", whole.fractionCompleted); part.completedUnitCount = 4; printf(" %.2f\n", whole.fractionCompleted);

        NSMutableString *ms = [NSMutableString stringWithCapacity:9]; [ms appendString:@"one two two"];
        NSUInteger hits = [ms replaceOccurrencesOfString:@"two" withString:@"2" options:0 range:NSMakeRange(0, 11)];
        [ms insertString:@"zero " atIndex:0]; [ms replaceCharactersInRange:NSMakeRange(5, 3) withString:@"é"]; [ms deleteCharactersInRange:NSMakeRange(0, 2)];
        printf("mutable %lu %s\n", (unsigned long)hits, [ms UTF8String]);

        NSMutableDictionary *d = [NSMutableDictionary new];
        Key *k1 = [Key new], *k2 = [Key new]; k1.v = k2.v = 9;
        d[(id)k1] = @"key"; d[(id)[NSURL URLWithString:@"http://a/"]] = @"url"; d[(id)[NSDate dateWithTimeIntervalSince1970:5]] = @"date";
        d[(id)@[@1, @"x"]] = @"array"; d[(id)[NSIndexPath indexPathForItem:3 inSection:1]] = @"path"; d[(id)u] = @"uuid";
        printf("keys %s %s %s %s %s %s\n", [d[(id)k2] UTF8String], [d[(id)[NSURL URLWithString:@"http://a/"]] UTF8String],
               [d[(id)[NSDate dateWithTimeIntervalSince1970:5]] UTF8String], [d[(id)@[@1, @"x"]] UTF8String],
               [d[(id)[NSIndexPath indexPathForItem:3 inSection:1]] UTF8String],
               [d[(id)[[NSUUID alloc] initWithUUIDString:u.UUIDString]] UTF8String]);
        printf("class name %s\n", [[c className] UTF8String]);
    }
    return 0;
}

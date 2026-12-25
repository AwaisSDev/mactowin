// Objective-C exceptions: @throw/@catch/@finally, NSExceptions raised by Foundation, exceptions that cross
// Foundation's own frames (sort comparators, blocks), C++ exceptions and destructors in the same stack.
extern "C" {
#import "FoundationMini.h"
int atoi(const char *);
int fflush(void *);
extern void *__stdoutp;
#define stdout __stdoutp
}
namespace std {                       // (libc++'s, declared here: no C++ headers needed)
class exception { public: virtual ~exception() noexcept; virtual const char *what() const noexcept; };
class runtime_error : public exception {
    const char *text;
public:
    explicit runtime_error(const char *);
    runtime_error(const runtime_error &) noexcept;
    ~runtime_error() noexcept override;
    const char *what() const noexcept override;
};
}
@interface NSException : NSObject
+ (NSException *)exceptionWithName:(NSString *)n reason:(NSString *)r userInfo:(NSDictionary *)i;
+ (void)raise:(NSString *)n format:(NSString *)f, ...;
- (instancetype)initWithName:(NSString *)n reason:(NSString *)r userInfo:(NSDictionary *)i;
@property (readonly) NSString *name, *reason;
@property (readonly) NSDictionary *userInfo;
@end
@interface NSArray (More)
- (id)objectAtIndexedSubscript:(NSUInteger)i;
- (void)enumerateObjectsUsingBlock:(void (^)(id o, NSUInteger i, BOOL *stop))b;
+ (instancetype)arrayWithObjects:(const id *)o count:(NSUInteger)n;
- (NSUInteger)countByEnumeratingWithState:(void *)s objects:(id __unsafe_unretained *)b count:(NSUInteger)n;
@end
@interface NSDictionary (More)
- (id)objectForKeyedSubscript:(id)k;
+ (instancetype)dictionaryWithObjects:(const id *)o forKeys:(const id *)k count:(NSUInteger)n;
@end
@interface NSObject (More)
- (Class)class;
- (int)intValue;
@end
@interface NSNumber (More)
+ (NSNumber *)numberWithInt:(int)v;
@end
extern "C" void NSSetUncaughtExceptionHandler(void (*)(NSException *));
extern "C" NSString *NSStringFromClass(Class c);

@interface CustomError : NSException
@property (assign) int code;
@end
@implementation CustomError
@end

@interface Plain : NSObject
@end
@implementation Plain
@end

struct Guard {
    const char *name;
    explicit Guard(const char *n) : name(n) {}
    ~Guard() { printf("  ~Guard %s\n", name); }
};

#ifdef __x86_64__
static double keep(double v) { __asm__ volatile("" : "+x"(v)); return v; }
#else
static double keep(double v) { __asm__ volatile("" : "+w"(v)); return v; }
#endif

static void thrower(int kind) {
    Guard g("thrower");
    switch (kind) {
        case 0: @throw [NSException exceptionWithName:@"Zero" reason:@"kind 0" userInfo:@{@"k": @"v"}];
        case 1: { CustomError *e = [[CustomError alloc] initWithName:@"Custom" reason:@"kind 1" userInfo:(NSDictionary *)nil]; e.code = 42; @throw e; }
        case 2: @throw [Plain new];
        case 3: throw std::runtime_error("kind 3");
        case 4: [NSException raise:@"Raised" format:@"%d of %@", 4, @"five"]; break;
        case 5: [@[@1, @2] objectAtIndex:7]; break;
    }
}

static void classify(int kind) {
    @try {
        @try { thrower(kind); }
        @finally { printf("  finally\n"); }
    }
    @catch (CustomError *e) { printf("%d: CustomError %d %s\n", kind, e.code, e.reason.UTF8String); }
    @catch (NSException *e) {
        printf("%d: NSException %s: %s %s\n", kind, e.name.UTF8String, e.reason.UTF8String,
               e.userInfo ? [e.userInfo[@"k"] UTF8String] : "-");
    }
    @catch (id e) { printf("%d: id %s\n", kind, NSStringFromClass([e class]).UTF8String); }
    @catch (...) { printf("%d: something else\n", kind); }
}

static void across(int kind) {
    double d = keep(1.25);                // (lives in d8, which the block's frames use too)
    NSArray *a = @[@3, @1, @2];
    @try {
        [a enumerateObjectsUsingBlock:^(id o, NSUInteger i, BOOL *stop) {
            Guard inner("block");
            double other = keep(99.0);
            if (i == 1) thrower(kind);
            printf("  item %d %.0f\n", [o intValue], other);
        }];
        printf("not reached\n");
    }
    @catch (NSException *e) { printf("across: %s, d=%.2f, first=%d\n", e.reason.UTF8String, d, [a[0] intValue]); }
}

static void rethrow() {
    @try {
        @try { thrower(0); }
        @catch (NSException *e) { printf("inner %s\n", e.name.UTF8String); @throw; }
    }
    @catch (NSException *e) { printf("outer %s\n", e.name.UTF8String); }
    // C++ through Foundation's frames, caught as C++
    try {
        (void)[@[@2, @1] sortedArrayUsingComparator:^NSInteger(id a, id b) {
            Guard inner("comparator");
            throw std::runtime_error("from a comparator");
        }];
    } catch (const std::exception &e) { printf("C++ caught %s\n", e.what()); }
    // an Objective-C object is not a std::exception, but catch (...) takes it
    try { try { thrower(0); } catch (const std::exception &) { printf("wrong\n"); } }
    catch (...) { printf("catch (...)\n"); }
}

static int nested(int depth) {
    @try {
        if (depth == 0) thrower(4);
        __block int r = 0;
        [@[@1] enumerateObjectsUsingBlock:^(id, NSUInteger, BOOL *) { r = nested(depth - 1); }];
        return r;
    }
    @finally { printf("  unwinding %d\n", depth); }
}

static void onUncaught(NSException *e) { printf("handler: %s\n", e.name.UTF8String); fflush(stdout); }

int main(int argc, const char *argv[]) {
    @autoreleasepool {
        for (int k = 0; k < 6; k++) classify(k);
        across(4);
        rethrow();
        @try { nested(3); }
        @catch (NSException *e) { printf("nested: %s\n", e.reason.UTF8String); }
        int n = 0;
        for (int i = 0; i < 200; i++) {
            @try { [NSException raise:@"Loop" format:@"%d", i]; }
            @catch (NSException *e) { n += e.reason.intValue; }
        }
        printf("sum %d\n", n);
        id lock = [NSObject new];
        @try { @synchronized (lock) { thrower(4); } }
        @catch (id) { @synchronized (lock) { printf("lock released\n"); } }
        NSMutableArray *m = [NSMutableArray arrayWithObjects:@1, @2, @3, nil];
        @try { for (id o in m) [m addObject:o]; }
        @catch (NSException *e) { printf("%s\n", e.name.UTF8String); }
        NSSetUncaughtExceptionHandler(&onUncaught);
        fflush(stdout);
        if (argc > 1) thrower(atoi(argv[1]));
    }
    return 0;
}

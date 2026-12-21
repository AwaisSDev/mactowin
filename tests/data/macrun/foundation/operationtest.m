/* Blocks (captured __block variables and blocks), NSOperation and its queue, delayed calls without a
 * run loop's window system, and NSPredicate. */
#import "FoundationMini.h"

@interface NSObject (KVOCalls)
- (void)willChangeValueForKey:(NSString *)k;
- (void)didChangeValueForKey:(NSString *)k;
@end
@interface NSOperation : NSObject
- (void)cancel; - (void)main; - (void)start;
@property (readonly, getter=isCancelled) BOOL cancelled;
@property (readonly, getter=isFinished) BOOL finished;
@property (readonly, getter=isExecuting) BOOL executing;
@property (readonly, getter=isReady) BOOL ready;
- (void)addDependency:(NSOperation *)op;
@property NSInteger queuePriority;
@property (copy) void (^completionBlock)(void);
- (void)waitUntilFinished;
@end
@interface NSBlockOperation : NSOperation
+ (instancetype)blockOperationWithBlock:(void (^)(void))b;
@end
@interface NSOperationQueue (More)
- (void)addOperation:(NSOperation *)op;
@property (getter=isSuspended) BOOL suspended;
@property (readonly) NSUInteger operationCount;
+ (NSOperationQueue *)currentQueue;
- (void)cancelAllOperations;
- (void)addOperations:(NSArray *)ops waitUntilFinished:(BOOL)wait;
- (void)addBarrierBlock:(void (^)(void))b;
@end
@interface NSPredicate : NSObject
+ (NSPredicate *)predicateWithFormat:(NSString *)f, ...;
+ (NSPredicate *)predicateWithBlock:(BOOL (^)(id, NSDictionary *))b;
- (BOOL)evaluateWithObject:(id)o;
@property (readonly, copy) NSString *predicateFormat;
@end
@interface NSCompoundPredicate : NSPredicate
+ (NSCompoundPredicate *)andPredicateWithSubpredicates:(NSArray *)a;
+ (NSCompoundPredicate *)notPredicateWithSubpredicate:(NSPredicate *)p;
@end
@interface NSMutableArray (More)
- (void)removeAllObjects; - (void)removeObject:(id)o;
@end
@interface NSNumber (More)
+ (NSNumber *)numberWithInt:(int)i;
@end
@interface NSDictionary (More)
- (id)objectForKeyedSubscript:(id)k;
+ (instancetype)dictionaryWithObjects:(const id [])o forKeys:(const id [])k count:(NSUInteger)n;
@end
@interface NSArray (Filter)
+ (instancetype)arrayWithObjects:(const id [])objects count:(NSUInteger)n;
- (NSArray *)filteredArrayUsingPredicate:(NSPredicate *)p;
- (NSString *)componentsJoinedByString:(NSString *)s;
@end

/* an operation that finishes some time after -start returns */
@interface Slow : NSOperation { BOOL _done, _going; }
@end
extern void dispatch_after(unsigned long long when, id queue, void (^b)(void));
extern unsigned long long dispatch_time(unsigned long long base, long long delta);
extern id dispatch_get_global_queue(long i, unsigned long f);
@implementation Slow
- (BOOL)isAsynchronous { return YES; }
- (BOOL)isExecuting { return _going; }
- (BOOL)isFinished { return _done; }
- (void)start {
    [self willChangeValueForKey:@"isExecuting"]; _going = YES; [self didChangeValueForKey:@"isExecuting"];
    dispatch_after(dispatch_time(0, 50000000), dispatch_get_global_queue(0, 0), ^{
        [self willChangeValueForKey:@"isFinished"];
        self->_going = NO; self->_done = YES;
        [self didChangeValueForKey:@"isFinished"];
    });
}
@end

typedef int (^Counter)(void);
__attribute__((noinline)) static Counter make_counter(int from) {
    __block int n = from;
    void (^bump)(int) = ^(int by) { n += by; };
    n += 1;                                     /* the box is shared with the function that made it */
    return ^{ bump(10); return n; };
}
__attribute__((noinline)) static void scribble(void) { volatile char junk[512]; for (int i = 0; i < 512; i++) junk[i] = 0x5a; }
__attribute__((noinline)) static Counter wrap(int (^__attribute__((noescape)) b)(void), int add) { return ^{ return b() + add; }; }

static void show(const char *what, NSArray *log) { printf("%s: %s\n", what, [[log componentsJoinedByString:@" "] UTF8String]); }

int main(void) {
    @autoreleasepool {
        Counter c = make_counter(1), other = make_counter(100);
        scribble();
        int one = c(), two = c(), three = other();
        int base = 5;
        Counter w = wrap(^{ return base; }, 2);
        scribble();
        printf("counters %d %d %d, wrapped %d\n", one, two, three, w());

        NSMutableArray *log = [NSMutableArray new];
        NSOperationQueue *q = [NSOperationQueue new];
        q.maxConcurrentOperationCount = 1;
        q.suspended = YES;
        NSOperation *(^op)(NSString *) = ^NSOperation *(NSString *s) {
            return [NSBlockOperation blockOperationWithBlock:^{ [log addObject:s]; }];
        };
        NSOperation *a = op(@"a"), *b = op(@"b"), *high = op(@"high"), *gone = op(@"gone");
        [a addDependency:b];
        high.queuePriority = 8;
        [q addOperation:a]; [q addOperation:gone]; [q addOperation:b]; [q addOperation:high];
        [gone cancel];
        printf("suspended: %lu waiting, a ready %d, b ready %d\n", (unsigned long)q.operationCount, a.ready, b.ready);
        q.suspended = NO;
        [q waitUntilAllOperationsAreFinished];
        show("order", log);
        printf("finished %d, gone finished %d cancelled %d, left %lu\n", a.finished, gone.finished, gone.cancelled,
               (unsigned long)q.operationCount);

        [log removeAllObjects];
        NSOperationQueue *wide = [NSOperationQueue new];
        Slow *slow = [Slow new];
        NSOperation *after = op(@"after slow");
        [after addDependency:slow];
        slow.completionBlock = ^{ [log addObject:@"completed"]; };
        [wide addOperations:@[slow, after] waitUntilFinished:NO];
        printf("slow finished yet %d\n", slow.finished);
        [after waitUntilFinished];
        [wide addBarrierBlock:^{ [log addObject:@"barrier"]; }];
        [wide addOperationWithBlock:^{ [log addObject:[NSOperationQueue currentQueue] == wide ? @"last" : @"wrong queue"]; }];
        [wide waitUntilAllOperationsAreFinished];
        [log removeObject:@"completed"];        /* (runs whenever it likes) */
        show("slow", log);

        NSArray *people = @[@{@"name": @"Ada", @"age": @36, @"tags": @[@"math", @"code"]},
                            @{@"name": @"Grace", @"age": @85, @"tags": @[@"navy"]},
                            @{@"name": @"linus", @"age": @54, @"tags": @[]}];
        NSPredicate *tests[] = {
            [NSPredicate predicateWithFormat:@"age > 40"],
            [NSPredicate predicateWithFormat:@"name BEGINSWITH[c] %@ OR age == %d", @"L", 36],
            [NSPredicate predicateWithFormat:@"%K CONTAINS 'a' AND NOT (age BETWEEN {80, 90})", @"name"],
            [NSPredicate predicateWithFormat:@"ANY tags == 'navy'"],
            [NSPredicate predicateWithFormat:@"tags.@count == 0 || name LIKE 'A*'"],
            [NSPredicate predicateWithFormat:@"name MATCHES '[A-Z].*a.*'"],
            [NSPredicate predicateWithFormat:@"name IN %@", @[@"Ada", @"Bob"]],
            [NSPredicate predicateWithBlock:^BOOL(id o, NSDictionary *v) { return [o[@"name"] length] == 5; }],
            [NSCompoundPredicate notPredicateWithSubpredicate:[NSPredicate predicateWithFormat:@"age < 50"]],
        };
        for (int i = 0; i < 9; i++) {
            NSMutableArray *names = [NSMutableArray new];
            for (NSDictionary *p in [people filteredArrayUsingPredicate:tests[i]]) [names addObject:p[@"name"]];
            printf("predicate %d: %s\n", i, [[names componentsJoinedByString:@","] UTF8String]);
        }
        printf("format: %s\n", [[tests[1] predicateFormat] UTF8String]);
        printf("self: %d %d\n", [[NSPredicate predicateWithFormat:@"SELF ENDSWITH 'ing'"] evaluateWithObject:@"running"],
               [[NSPredicate predicateWithFormat:@"SELF.length > 3 && SELF != nil"] evaluateWithObject:@"abc"]);
    }
    return 0;
}

/* JavaScriptCore: scripts, values both ways, blocks and exported objects as functions, exceptions; the C interface. */
#import "FoundationMini.h"

@class JSContext, JSValue, JSVirtualMachine;
@protocol JSExport @end
@interface NSObject (Js)
- (NSString *)description;
@end
@interface JSContext : NSObject
- (JSValue *)evaluateScript:(NSString *)s;
- (JSValue *)objectForKeyedSubscript:(id)k;
- (void)setObject:(id)o forKeyedSubscript:(id)k;
@property (copy) void (^exceptionHandler)(JSContext *c, JSValue *e);
@property (strong) JSValue *exception;
+ (JSContext *)currentContext;
+ (NSArray *)currentArguments;
@property (readonly) void *JSGlobalContextRef;
@end
@interface JSValue : NSObject
- (NSString *)toString;
- (id)toObject;
- (double)toDouble;
- (int)toInt32;
- (BOOL)toBool;
- (BOOL)isUndefined;
- (JSValue *)callWithArguments:(NSArray *)a;
- (JSValue *)invokeMethod:(NSString *)m withArguments:(NSArray *)a;
- (JSValue *)valueForProperty:(NSString *)p;
- (void)setValue:(id)v forProperty:(NSString *)p;
- (JSValue *)objectForKeyedSubscript:(id)k;
@end
@interface NSNumber (Js)
+ (NSNumber *)numberWithInt:(int)i;
@end
@interface NSDictionary (Js)
- (id)objectForKeyedSubscript:(id)k;
+ (instancetype)dictionaryWithObjects:(const id [])o forKeys:(const id [])k count:(NSUInteger)n;
@end
@interface NSArray (Js)
+ (instancetype)arrayWithObjects:(const id [])o count:(NSUInteger)n;
- (NSString *)componentsJoinedByString:(NSString *)s;
@end

typedef unsigned long size_t;
typedef const void *Ref;
extern Ref JSStringCreateWithUTF8CString(const char *), JSContextGetGlobalObject(Ref), JSValueMakeNumber(Ref, double),
    JSEvaluateScript(Ref, Ref, Ref, Ref, int, Ref *), JSObjectMakeFunctionWithCallback(Ref, Ref, void *), JSValueCreateJSONString(Ref, Ref, unsigned, Ref *),
    JSGlobalContextCreate(void *), JSValueToStringCopy(Ref, Ref, Ref *);
extern double JSValueToNumber(Ref, Ref, Ref *);
extern void JSObjectSetProperty(Ref, Ref, Ref, Ref, unsigned, Ref *), JSGlobalContextRelease(Ref), JSStringRelease(Ref);
extern size_t JSStringGetUTF8CString(Ref, char *, size_t);

@protocol PointExport <JSExport>
@property double x;
@property (readonly) NSString *name;
- (double)distanceTo:(double)x and:(double)y;
- (NSString *)greet:(NSString *)who;
@end
@interface Point : NSObject <PointExport> @property double y; @end
@implementation Point
@synthesize x = _x;
- (NSString *)name { return @"a point"; }
- (double)distanceTo:(double)x and:(double)y { return (_x - x) * (_x - x) + (_y - y) * (_y - y); }
- (NSString *)greet:(NSString *)who { return [NSString stringWithFormat:@"hello %@", who]; }
@end

static Ref add(Ref c, Ref f, Ref this, size_t n, const Ref args[], Ref *exception) {
    double sum = 0;
    for (size_t i = 0; i < n; i++) sum += JSValueToNumber(c, args[i], exception);
    return JSValueMakeNumber(c, sum);
}

int main(void) {
    @autoreleasepool {
        JSContext *c = [JSContext new];
        printf("%s %g\n", [[[c evaluateScript:@"`é ${[1, 2, 3].map(x => x * x).join()}`"] toString] UTF8String],
               [[c evaluateScript:@"let half = 0.5; half ** 2"] toDouble]);
        JSValue *v = [c evaluateScript:@"({list: [1, 'two', null, true, 2.5], when: new Date(1000), sub: {a: 1}})"];
        NSDictionary *d = [v toObject];
        printf("%s, %s\n", [[d[@"list"] componentsJoinedByString:@" "] UTF8String], [[d[@"sub"] description] UTF8String]);

        c[@"numbers"] = @[@1, @2, @{@"k": @"v"}];
        c[@"shout"] = ^(NSString *s, int times) { return [NSString stringWithFormat:@"%@!%d (%d)", s, times, (int)[[JSContext currentArguments] count]]; };
        printf("%s %s\n", [[[c evaluateScript:@"numbers[2].k + numbers.length"] toString] UTF8String],
               [[[c evaluateScript:@"shout('hey', 3.9, 0)"] toString] UTF8String]);
        [c evaluateScript:@"function twice(x) { return 2 * x } class Dog { constructor(n) { this.n = n } bark() { return this.n + ' wuff' } }; var dog = new Dog('Rex')"];
        printf("%d %s\n", [[c[@"twice"] callWithArguments:@[@21]] toInt32], [[[c[@"dog"] invokeMethod:@"bark" withArguments:@[]] toString] UTF8String]);

        Point *p = [Point new];
        p.x = 1, p.y = 2;
        c[@"p"] = p;
        printf("%s, x now %g, same %d\n", [[[c evaluateScript:@"p.x = p.x + 3; [p.name, p.x, p.distanceToAnd(4, 5), p.greet('you')].join('; ')"] toString] UTF8String],
               p.x, [[c evaluateScript:@"p"] toObject] == (id)p);

        [c evaluateScript:@"nothing.here"];
        printf("exception: %s\n", [[c.exception toString] UTF8String]);
        c.exceptionHandler = ^(JSContext *c, JSValue *e) { printf("handler: %s\n", [[e toString] UTF8String]); };
        JSValue *u = [c evaluateScript:@"throw new RangeError('too far')"];
        printf("undefined %d, still works %d\n", [u isUndefined], [[c evaluateScript:@"1 + 1"] toInt32]);

        Ref k = JSGlobalContextCreate(0), name = JSStringCreateWithUTF8CString("add"), e = 0;
        JSObjectSetProperty(k, JSContextGetGlobalObject(k), name, JSObjectMakeFunctionWithCallback(k, name, (void *)add), 0, 0);
        Ref script = JSStringCreateWithUTF8CString("JSON.stringify({sum: add(1, 2, 3.5), re: 'a1b22'.replace(/\\d+/g, m => `<${m}>`), big: (2n ** 70n).toString()})");
        Ref r = JSEvaluateScript(k, script, 0, 0, 1, &e);
        char out[200];
        JSStringGetUTF8CString(JSValueToStringCopy(k, r, 0), out, sizeof out);
        printf("%s %d\n", out, e != 0);
        JSStringRelease(script);
        JSGlobalContextRelease(k);
    }
    return 0;
}

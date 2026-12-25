/* Collections that compiled code and Python change in turn (see mactowin/macrun/containers.py): random operations, checked against
 * plain C arrays; every so often one that only Python answers looks at the result. */
#import "FoundationMini.h"
extern int printf(const char *, ...);
extern int strcmp(const char *, const char *);
typedef unsigned u32;
@interface NSObject (Shared)
+ (id)array;
+ (id)set;
+ (id)dictionary;
+ (id)stringWithFormat:(NSString *)f, ...;
+ (id)orderedSetWithArray:(id)a;
+ (id)stringWithString:(id)s;
- (int)intValue;
- (BOOL)isKindOfClass:(Class)c;
- (void)appendString:(id)s;
- (id)copy;
- (id)mutableCopy;
+ (id)arrayWithObjects:(const id *)o count:(NSUInteger)n;
+ (id)arrayWithArray:(id)a;
+ (id)dictionaryWithObjects:(const id *)o forKeys:(const id *)k count:(NSUInteger)n;
@end
@interface NSMutableString : NSString
@end
@interface NSNumber (Shared)
+ (NSNumber *)numberWithInt:(int)i;
@end
@interface NSArray (Shared)
+ (id)arrayWithObjects:(const id *)o count:(NSUInteger)n;
- (BOOL)containsObject:(id)o;
- (NSUInteger)indexOfObject:(id)o;
- (NSArray *)subarrayWithRange:(NSRange)r;
- (NSArray *)arrayByAddingObject:(id)o;
- (NSString *)componentsJoinedByString:(NSString *)s;
- (BOOL)isEqualToArray:(NSArray *)a;
- (void)enumerateObjectsUsingBlock:(void (^)(id, NSUInteger, BOOL *))b;
@end
@interface NSMutableArray (Shared)
- (void)insertObject:(id)o atIndex:(NSUInteger)i;
- (void)removeObjectAtIndex:(NSUInteger)i;
- (void)removeLastObject;
- (void)exchangeObjectAtIndex:(NSUInteger)i withObjectAtIndex:(NSUInteger)j;
- (void)replaceObjectAtIndex:(NSUInteger)i withObject:(id)o;
- (void)sortUsingComparator:(NSInteger (^)(id, id))c;
- (void)addObjectsFromArray:(id)a;
- (void)removeObjectsInRange:(NSRange)r;
@end
@interface NSSet (Shared)
- (BOOL)containsObject:(id)o;
- (NSArray *)allObjects;
- (BOOL)isEqualToSet:(NSSet *)s;
- (BOOL)isSubsetOfSet:(NSSet *)s;
@end
@interface NSMutableSet (Shared)
- (void)addObject:(id)o;
- (void)removeObject:(id)o;
- (void)unionSet:(NSSet *)s;
- (void)minusSet:(NSSet *)s;
- (void)intersectSet:(NSSet *)s;
@end
@interface NSDictionary (Shared)
+ (id)dictionaryWithObjects:(const id *)o forKeys:(const id *)k count:(NSUInteger)n;
- (id)objectForKey:(id)k;
- (NSArray *)allKeys;
- (NSArray *)allKeysForObject:(id)o;
- (NSUInteger)count;
@end
@interface NSMutableDictionary (Shared)
- (void)setObject:(id)o forKey:(id)k;
- (void)removeObjectForKey:(id)k;
@end

/* keys: numbers, strings, objects of a class of the program's own whose hash is poor */
@interface Key : NSObject { @public int n; }
@end
@implementation Key
- (NSUInteger)hash { return n % 5; }
- (BOOL)isEqual:(id)o { return self == o || ([(NSObject *)o isKindOfClass:[Key class]] && ((Key *)o)->n == n); }
- (id)copyWithZone:(void *)z { Key *k = [Key new]; k->n = n; return k; }
@end
static id key(int n) {
    if (n % 3 == 0) return [NSNumber numberWithInt:n];
    if (n % 3 == 1) return n % 2 ? [NSString stringWithFormat:@"key %d", n] : [NSString stringWithFormat:@"\u00e9%d", n];
    Key *k = [Key new];
    k->n = n;
    return k;
}
static int number(id k) {
    if ([(NSObject *)k isKindOfClass:[Key class]]) return ((Key *)k)->n;
    if ([(NSObject *)k isKindOfClass:[NSNumber class]]) return [(NSObject *)k intValue];
    const char *s = [(NSString *)k UTF8String];
    int v = 0;
    for (; *s; s++) if (*s >= '0' && *s <= '9') v = v * 10 + *s - '0';
    return v;
}
static u32 seed = 12345;
static int rnd(int n) { seed = seed * 1103515245u + 12345u; return (int)((seed >> 16) % (u32)n); }

static int bad, steps = 4000;
#define CHECK(c, ...) do { if (!(c) && bad++ < 10) { printf("line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

static void arrays(void) {
    NSMutableArray *a = [NSMutableArray array];
    static int model[4000];
    int n = 0;
    for (int step = 0; step < steps; step++) {
        int op = rnd(20), x = rnd(100), at = n ? rnd(n) : 0;
        if (op < 6) { [a addObject:key(x)]; model[n++] = x; }
        else if (op == 6) { [a insertObject:key(x) atIndex:at]; for (int i = n++; i > at; i--) model[i] = model[i - 1]; model[at] = x; }
        else if (op == 7 && n) { [a removeObjectAtIndex:at]; n--; for (int i = at; i < n; i++) model[i] = model[i + 1]; }
        else if (op == 8 && n) { [a removeLastObject]; n--; }
        else if (op == 9 && n) { [a replaceObjectAtIndex:at withObject:key(x)]; model[at] = x; }
        else if (op == 10 && n > 1) { int b = rnd(n); [a exchangeObjectAtIndex:at withObjectAtIndex:b]; int t = model[at]; model[at] = model[b]; model[b] = t; }
        else if (op == 11) { int first = -1; for (int i = n; i--;) if (model[i] == x) first = i;
            CHECK([a containsObject:key(x)] == (first >= 0), "contains %d", x);
            CHECK([a indexOfObject:key(x)] == (first < 0 ? 0x7fffffffffffffffUL : (NSUInteger)first), "index of %d", x); }
        else if (op == 12 && n > 40) { [a removeObjectsInRange:(NSRange){ 10, 20 }]; n -= 20; for (int i = 10; i < n; i++) model[i] = model[i + 20]; }
        else if (op == 13 && n && n < 1000) { NSArray *part = [a subarrayWithRange:(NSRange){ at, n - at }]; [a addObjectsFromArray:part]; for (int i = at, m = n; i < m; i++) model[n++] = model[i]; }
        else if (op == 14 && step % 7 == 0) { [a sortUsingComparator:^(id p, id q) { return (NSInteger)(number(p) % 10 - number(q) % 10); }];
            for (int i = 1; i < n; i++) for (int j = i; j && model[j - 1] % 10 > model[j] % 10; j--) { int t = model[j]; model[j] = model[j - 1]; model[j - 1] = t; } }
        else if (op == 15 && n) CHECK(number([a objectAtIndex:at]) == model[at], "at %d", at);
        else if (op == 16) { NSArray *c = [a copy], *more = [c arrayByAddingObject:key(x)]; CHECK([more count] == (NSUInteger)n + 1 && [c isEqualToArray:a] && ![more isEqualToArray:a], "copies"); }
        CHECK([a count] == (NSUInteger)n, "count %lu not %d after %d", [a count], n, op);
        if (step % 100 == 0) { __block int wrong = 0; [a enumerateObjectsUsingBlock:^(id o, NSUInteger i, BOOL *stop) { wrong += number(o) != model[i]; }]; CHECK(!wrong, "%d wrong", wrong); }
    }
    NSMutableArray *names = [NSMutableArray array];
    for (id o in a) if ([names count] < 8) [names addObject:[NSString stringWithFormat:@"%d", number(o)]];
    printf("array: %lu, %s\n", [a count], [[names componentsJoinedByString:@" "] UTF8String]);
}

static void tables(void) {
    NSMutableSet *s = [NSMutableSet set], *t = [NSMutableSet set];
    NSMutableDictionary *d = [NSMutableDictionary dictionary];
    int in[200] = { 0 }, there[200] = { 0 }, value[200] = { 0 }, n = 0, pairs = 0;
    for (int step = 0; step < steps + steps / 2; step++) {
        int op = rnd(16), x = rnd(200);
        if (op < 4) { [s addObject:key(x)]; n += !in[x]; in[x] = 1; }
        else if (op < 6) { [s removeObject:key(x)]; n -= in[x]; in[x] = 0; }
        else if (op == 6) CHECK([s containsObject:key(x)] == in[x], "contains %d", x);
        else if (op < 9) { [d setObject:[NSNumber numberWithInt:step] forKey:key(x)]; pairs += !there[x]; there[x] = 1; value[x] = step; }
        else if (op == 9) { [d removeObjectForKey:key(x)]; pairs -= there[x]; there[x] = 0; }
        else if (op == 10) { id v = [d objectForKey:key(x)]; CHECK(v ? there[x] && [(NSObject *)v intValue] == value[x] : !there[x], "value of %d", x); }
        else if (op == 11 && step % 5 == 0) { [t addObject:key(x)]; [s unionSet:t]; for (id o in t) { int k = number(o); n += !in[k]; in[k] = 1; } CHECK([t isSubsetOfSet:s], "subset"); }
        else if (op == 12 && step % 11 == 0) { [s minusSet:t]; for (id o in t) { int k = number(o); n -= in[k]; in[k] = 0; } }
        else if (op == 13 && step % 50 == 0) { NSMutableSet *c = [s mutableCopy]; [c intersectSet:t]; CHECK([c isSubsetOfSet:t] && [c isSubsetOfSet:s], "intersection"); CHECK([[s copy] isEqualToSet:s], "equal copy"); }
        else if (op == 14 && step % 20 == 0) { int seen = 0; for (id o in s) seen += in[number(o)]; CHECK(seen == n && [[s allObjects] count] == (NSUInteger)n, "all %d of %d", seen, n); }
        else if (op == 15 && step % 20 == 0) { int seen = 0; for (id k in d) seen += there[number(k)] && [(NSObject *)[d objectForKey:k] intValue] == value[number(k)]; CHECK(seen == pairs && [[d allKeys] count] == (NSUInteger)pairs, "keys %d of %d", seen, pairs); }
        CHECK([s count] == (NSUInteger)n && [d count] == (NSUInteger)pairs, "counts %lu/%d %lu/%d after %d", [s count], n, [d count], pairs, op);
    }
    printf("tables: %lu %lu %lu\n", [s count], [t count], [d count]);
    NSMutableString *changing = [NSMutableString stringWithString:@"one"];
    [d setObject:@"first" forKey:changing];
    [changing appendString:@" more"];
    printf("keys are copied: %d %d\n", [d objectForKey:@"one"] != nil, [d objectForKey:changing] != nil);
    id sets = [NSMutableSet set];
    [sets addObject:@[ @1, @"a" ]];
    [sets addObject:[NSMutableArray arrayWithArray:@[ @1, @"a" ]]];
    [sets addObject:@{ @"k": @[ @2 ] }];
    printf("containers as elements: %lu %d %d\n", [sets count], [sets containsObject:@{ @"k": @[ @2 ] }], [sets containsObject:@{ @"k": @[ @3 ] }]);
}

int main(int argc, char **argv) { @autoreleasepool {
    if (argc > 1) steps = 600;
    arrays();
    tables();
    printf("%d wrong\n", bad);
} return 0; }

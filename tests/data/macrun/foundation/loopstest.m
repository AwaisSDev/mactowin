// for ... in gives a collection room on the stack to put objects into. What lay there before, addresses of blocks long gone among it,
// is nobody's: it must not be counted. (Only in programs with Swift does maclayer count what it is given: hence swift_retain.)
#include "FoundationMini.h"
#include <stdio.h>
extern void *_Block_copy(const void *);
extern void _Block_release(const void *);
extern void *swift_retain(void *);
@interface NSArray (More)
+ (instancetype)arrayWithObjects:(const id *)o count:(NSUInteger)n;
- (id)objectEnumerator;
- (NSUInteger)countByEnumeratingWithState:(void *)s objects:(id __unsafe_unretained *)b count:(NSUInteger)n;
@end
@interface NSSet (More)
+ (instancetype)setWithArray:(NSArray *)a;
- (id)objectEnumerator;
- (NSUInteger)countByEnumeratingWithState:(void *)s objects:(id __unsafe_unretained *)b count:(NSUInteger)n;
@end

static int count(const void *block) { return ((const int *)block)[2] & 0xFFFE; }

__attribute__((noinline)) static void leave(const void *address) {         /* all over the stack */
    const void *volatile there[200];
    for (int i = 0; i < 200; i++) there[i] = address;
    (void)there[7];
}

__attribute__((noinline)) static int loop(id those) {
    int n = 0;
    for (NSString *s in (NSArray *)those) n += (int)s.length;
    return n;
}

int main(void) {
    swift_retain(0);
    @autoreleasepool {
        int captured = 5;
        const void *block = _Block_copy((__bridge const void *)^{ printf("%d\n", captured); });
        int before = count(block);
        _Block_release(block);
        int gone = count(block);
        id words[3] = {@"one", @"three", @"eleven"};
        NSArray *list = [NSArray arrayWithObjects:words count:3];
        leave(block);
        int a = loop([list objectEnumerator]);
        leave(block);
        int b = loop([[NSSet setWithArray:list] objectEnumerator]);
        printf("counted %d, gone %d, letters %d %d, still %d\n", before, gone, a, b, count(block));
    }
    return 0;
}

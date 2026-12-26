// Programs write beyond the end of what they asked for. Behind mutable data there is some room, as Apple's has it (iTerm2 clears one
// character too many in each of its lines); behind other memory there is not: the size of the next block is lost, and still nothing
// that is needed may be taken for unused.
#include "FoundationMini.h"
#include <stdio.h>
extern void *malloc(unsigned long);
extern unsigned long malloc_size(const void *);
extern void *memset(void *, int, unsigned long);
@interface NSString (Same)
- (BOOL)isEqualToString:(NSString *)s;
@end
@interface NSMutableData (Lines)
+ (instancetype)dataWithLength:(NSUInteger)n;
- (void *)mutableBytes;
- (void)increaseLengthBy:(NSUInteger)n;
@end

enum { MANY = 300 };
typedef struct { void *text[MANY]; } Kept;

/* Two blocks, one right behind the other. */
static void *pair(unsigned long n, unsigned long m, void **second) {
    for (;;) {
        char *a = malloc(n), *b = malloc(m);
        if (b - a == (long)n + 16) return *second = b, a;
    }
}

__attribute__((noinline)) static Kept *keep(void) {
    Kept *k = malloc(sizeof *k);
    for (int i = 0; i < MANY; i++) k->text[i] = (__bridge_retained void *)([NSString stringWithFormat:@"kept, number %d", i]);
    return k;
}

__attribute__((noinline)) static unsigned long churn(int n) {
    unsigned long total = 0;
    for (int i = 0; i < n; i++) @autoreleasepool { total += [NSString stringWithFormat:@"forgotten, number %d", i].length; }
    return total;
}

static Kept **where;

int main(void) {
    @autoreleasepool {
        void *(*volatile fill)(void *, int, unsigned long) = memset;
        NSMutableArray *lines = [NSMutableArray new];
        int whole = 0;
        for (int width = 60; width < 100; width++) {
            NSMutableData *line = [NSMutableData dataWithLength:12 * (width + 1)];
            const void *behind = (const char *)line.bytes + (malloc_size(line.bytes) + 16);
            for (int i = 0; i < 50 && !malloc_size(behind); i++) fill(malloc(20000), 1, 8);
            unsigned long size = malloc_size(behind);
            fill(line.mutableBytes, width, 12 * (width + 2));
            int same = malloc_size(behind) == size;
            [line increaseLengthBy:12];
            whole += ((const unsigned char *)line.bytes)[12 * (width + 1) - 1] == width && !((const unsigned char *)line.bytes)[12 * (width + 1)]
                && same;
            [lines addObject:line];
        }
        printf("lines %d of 40\n", whole);

        void *second, *room = pair(912, 64, &second);
        where = second;
        fill(room, 0, 920);                                                    // (the second one's size is lost)
        where[0] = where[1] = where[2] = where[3] = keep();
        printf("churned %lu\n", churn(4000) + churn(4000));
        int right = 0;
        for (int i = 0; i < MANY; i++)
            right += [(__bridge NSString *)where[0]->text[i] isEqualToString:[NSString stringWithFormat:@"kept, number %d", i]];
        printf("still there %d of %d\n", right, MANY);
    }
    return 0;
}

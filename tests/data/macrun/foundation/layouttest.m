// A class whose superclass has grown since it was compiled: its variables move, and keep the alignment they need.
#include "layoutbase.h"
#include <stdio.h>
@interface Base (Sum) - (int)sum; @end
@interface Child : Base { @public char flag; id thing; double number; } @end
@implementation Child @end
@interface Small : Base { @public char one, two; } @end
@implementation Small @end
int main(void) {
    Child *c = [Child new];
    c->flag = 7;
    c->thing = [NSString stringWithFormat:@"thing %d", 5];
    c->number = 2.5;
    Small *s = [Small new];
    s->one = 8, s->two = 9;
    printf("sum %d, flag %d, %s, %.1f\n", [c sum], c->flag, [c->thing UTF8String], c->number);
    printf("aligned %d %d, small at %d\n", (int)((unsigned long)&c->thing & 7), (int)((unsigned long)&c->number & 7), (int)(&s->one - (char *)(__bridge void *)s));
    return [s sum] + s->one + s->two - 27;
}

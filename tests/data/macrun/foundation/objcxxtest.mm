/* Objective-C++ instance variables: alloc runs their constructors (superclass first); plus the string
 * searches, whose result is a two-register NSRange. */
extern "C" {
#import "FoundationMini.h"
}
@interface NSString (Search)
- (NSRange)rangeOfString:(NSString *)s;
- (NSRange)rangeOfString:(NSString *)s options:(NSUInteger)o;
- (NSRange)rangeOfString:(NSString *)s options:(NSUInteger)o range:(NSRange)r;
@end

static int order = 0;
struct Counter {
    int value, built;
    Counter() : value(41), built(++order) {}
};
struct Linked {              /* like std::map: empty means "begins at my own end" */
    Linked *begin;
    int size;
    Linked() : begin(this), size(0) {}
};

@interface Base : NSObject { @public Counter a; }
@end
@implementation Base
@end
@interface Derived : Base { @public Linked l; Counter b; }
@end
@implementation Derived
@end

static void show(const char *what, NSRange r) {
    if (r.length) printf("%s %lu+%lu\n", what, (unsigned long)r.location, (unsigned long)r.length);
    else printf("%s none %d\n", what, r.location == 0x7FFFFFFFFFFFFFFFul);
}

int main(void) {
    Derived *d = [[Derived alloc] init];
    printf("ivars %d %d, order %d %d, linked %d\n", d->a.value, d->b.value, d->a.built, d->b.built, d->l.begin == &d->l);
    NSString *s = @"one two one";
    show("first", [s rangeOfString:@"one"]);
    show("two", [s rangeOfString:@"two"]);
    show("last", [s rangeOfString:@"ONE" options:1 | 4]);
    NSRange rest = {1, 10};
    show("within", [s rangeOfString:@"one" options:0 range:rest]);
    show("missing", [s rangeOfString:@"six"]);
    return 0;
}

/* NSAttributedString: runs, UTF-16 ranges, editing, mutableString, and a program's own subclass that keeps
 * its text itself and is used through the primitive methods. */
#import "FoundationMini.h"
extern int printf(const char *, ...);
static inline NSRange R(NSUInteger l, NSUInteger n) { NSRange r = {l, n}; return r; }

@interface NSMutableString : NSString
- (void)appendString:(NSString *)s;
- (void)appendFormat:(NSString *)f, ...;
- (NSUInteger)replaceOccurrencesOfString:(NSString *)a withString:(NSString *)b options:(NSUInteger)o range:(NSRange)r;
- (void)deleteCharactersInRange:(NSRange)r;
@end
@interface NSObject (Copying)
- (id)copy;
- (id)mutableCopy;
@end
@interface NSAttributedString : NSObject
- (instancetype)initWithString:(NSString *)s;
- (instancetype)initWithString:(NSString *)s attributes:(NSDictionary *)a;
- (instancetype)initWithAttributedString:(NSAttributedString *)s;
- (NSString *)string;
- (NSUInteger)length;
- (NSDictionary *)attributesAtIndex:(NSUInteger)i effectiveRange:(NSRange *)r;
- (id)attribute:(NSString *)n atIndex:(NSUInteger)i effectiveRange:(NSRange *)r;
- (id)attribute:(NSString *)n atIndex:(NSUInteger)i longestEffectiveRange:(NSRange *)r inRange:(NSRange)in;
- (NSAttributedString *)attributedSubstringFromRange:(NSRange)r;
- (void)enumerateAttribute:(NSString *)n inRange:(NSRange)r options:(NSUInteger)o
                usingBlock:(void (^)(id value, NSRange range, BOOL *stop))b;
- (void)enumerateAttributesInRange:(NSRange)r options:(NSUInteger)o
                        usingBlock:(void (^)(NSDictionary *a, NSRange range, BOOL *stop))b;
- (BOOL)isEqualToAttributedString:(NSAttributedString *)s;
@end
@interface NSMutableAttributedString : NSAttributedString
- (void)replaceCharactersInRange:(NSRange)r withString:(NSString *)s;
- (void)replaceCharactersInRange:(NSRange)r withAttributedString:(NSAttributedString *)s;
- (void)setAttributes:(NSDictionary *)a range:(NSRange)r;
- (void)addAttribute:(NSString *)n value:(id)v range:(NSRange)r;
- (void)addAttributes:(NSDictionary *)a range:(NSRange)r;
- (void)removeAttribute:(NSString *)n range:(NSRange)r;
- (void)insertAttributedString:(NSAttributedString *)s atIndex:(NSUInteger)i;
- (void)appendAttributedString:(NSAttributedString *)s;
- (void)deleteCharactersInRange:(NSRange)r;
- (void)setAttributedString:(NSAttributedString *)s;
- (NSMutableString *)mutableString;
@end

/* Keeps its text in another string and counts what reaches it. */
@interface Own : NSMutableAttributedString { NSMutableAttributedString *_text; int _replaced, _set; }
- (void)report;
@end
@implementation Own
- (instancetype)init { if ((self = [super init])) _text = [[NSMutableAttributedString alloc] initWithString:@""]; return self; }
- (NSString *)string { return [_text string]; }
- (NSDictionary *)attributesAtIndex:(NSUInteger)i effectiveRange:(NSRange *)r { return [_text attributesAtIndex:i effectiveRange:r]; }
- (void)replaceCharactersInRange:(NSRange)r withString:(NSString *)s { _replaced++; [_text replaceCharactersInRange:r withString:s]; }
- (void)setAttributes:(NSDictionary *)a range:(NSRange)r { _set++; [_text setAttributes:a range:r]; }
- (void)report { printf("own: %d replaced, %d set\n", _replaced, _set); }
@end

static void show(const char *what, NSAttributedString *s) {
    printf("%s:", what);
    [s enumerateAttributesInRange:R(0, [s length]) options:0 usingBlock:^(NSDictionary *a, NSRange r, BOOL *stop) {
        NSArray *keys = [a keysSortedByValueUsingSelector:@selector(compare:)];
        printf(" %lu+%lu{%s}", r.location, r.length, [[keys componentsJoinedByString:@","] UTF8String]);
    }];
    printf(" \"%s\"\n", [[s string] UTF8String]);
}

int main(void) {
    NSDictionary *a = [NSDictionary dictionaryWithObjectsAndKeys:@"1", @"A", nil];
    NSMutableAttributedString *s = [[NSMutableAttributedString alloc] initWithString:@"Hello, world" attributes:a];
    [s addAttribute:@"B" value:@"2" range:R(3, 4)];
    show("add", s);
    [s addAttribute:@"B" value:@"2" range:R(7, 2)];          /* joins the run before it */
    show("joined", s);
    [s replaceCharactersInRange:R(2, 3) withString:@"L"];
    show("replaced", s);
    [s insertAttributedString:[[NSAttributedString alloc] initWithString:@"--"] atIndex:0];
    [s removeAttribute:@"A" range:R(0, 6)];
    show("removed", s);
    [s deleteCharactersInRange:R(0, 2)];
    show("deleted", s);
    [[s mutableString] appendString:@"!"];
    NSUInteger n = [[s mutableString] replaceOccurrencesOfString:@"o" withString:@"00" options:0 range:R(0, [s length])];
    printf("%lu ", n);
    show("mutable string", s);

    NSRange r;
    id v = [s attribute:@"B" atIndex:3 effectiveRange:&r];
    printf("attribute %s %lu+%lu\n", v ? "found" : "nil", r.location, r.length);
    v = [s attribute:@"A" atIndex:8 longestEffectiveRange:&r inRange:R(7, 3)];
    printf("longest %s %lu+%lu\n", v ? "found" : "nil", r.location, r.length);
    [s enumerateAttribute:@"A" inRange:R(0, [s length]) options:2 usingBlock:^(id value, NSRange q, BOOL *stop) {
        printf("reverse %s %lu+%lu\n", value ? "A" : "-", q.location, q.length);
    }];

    NSMutableAttributedString *e = [[NSMutableAttributedString alloc] initWithString:@"a\U0001F600b"];
    [e addAttribute:@"A" value:@"1" range:R(3, 1)];           /* the b: the emoji takes two units */
    show("emoji", e);
    show("sub", [e attributedSubstringFromRange:R(1, 3)]);
    NSAttributedString *copy = [e copy];
    printf("equal %d", [copy isEqualToAttributedString:e]);
    [e addAttribute:@"A" value:@"3" range:R(0, 1)];
    printf(" %d, still %lu\n", [copy isEqualToAttributedString:e], [copy length]);

    Own *own = [[Own alloc] init];
    [own setAttributedString:s];
    [own addAttribute:@"C" value:@"3" range:R(0, 5)];
    [own appendAttributedString:copy];
    show("own", own);

    [own report];
    printf("length %lu, equal %d\n", [own length], [[own copy] isEqualToAttributedString:own]);
    return 0;
}

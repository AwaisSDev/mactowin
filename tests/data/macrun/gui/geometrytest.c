/* The arithmetic with rectangles and transforms: thousands of random cases, odd ones among them, in one number for each function.
 * The compiled functions (tools/macrun-collections/geometry.c) and the Python ones have to agree. */
#include <stdio.h>
#include <string.h>
typedef unsigned long u64;
typedef struct { double x, y; } P;
typedef struct { double w, h; } S;
typedef struct { P o; S s; } R;
typedef struct { double a, b, c, d, tx, ty; } T;
#define RECT_TO_D(X) X(CGRectGetMinX) X(CGRectGetMinY) X(CGRectGetMaxX) X(CGRectGetMaxY) X(CGRectGetMidX) X(CGRectGetMidY) X(CGRectGetWidth) X(CGRectGetHeight)
#define RECT_TO_B(X) X(CGRectIsNull) X(CGRectIsEmpty) X(CGRectIsInfinite) X(NSIsEmptyRect)
#define RECT_DD_R(X) X(CGRectInset) X(CGRectOffset) X(NSInsetRect) X(NSOffsetRect)
#define RECTS_R(X) X(CGRectUnion) X(CGRectIntersection) X(NSUnionRect) X(NSIntersectionRect)
#define RECTS_B(X) X(CGRectIntersectsRect) X(CGRectContainsRect) X(CGRectEqualToRect) X(NSIntersectsRect) X(NSContainsRect) X(NSEqualRects)
#define D(f) extern double f(R);
#define B(f) extern _Bool f(R);
#define DD(f) extern R f(R, double, double);
#define RR(f) extern R f(R, R);
#define BB(f) extern _Bool f(R, R);
RECT_TO_D(D) RECT_TO_B(B) RECT_DD_R(DD) RECTS_R(RR) RECTS_B(BB)
extern R CGRectStandardize(R), CGRectApplyAffineTransform(R, T);
extern _Bool CGRectContainsPoint(R, P), NSPointInRect(P, R), NSMouseInRect(P, R, _Bool), CGPointEqualToPoint(P, P), CGSizeEqualToSize(S, S);
extern _Bool CGAffineTransformIsIdentity(T), CGAffineTransformEqualToTransform(T, T);
extern T CGAffineTransformMake(double, double, double, double, double, double), CGAffineTransformTranslate(T, double, double);
extern T CGAffineTransformScale(T, double, double), CGAffineTransformConcat(T, T), CGAffineTransformInvert(T);
extern P CGPointApplyAffineTransform(P, T);
extern S CGSizeApplyAffineTransform(S, T);
extern const T CGAffineTransformIdentity;
extern const R CGRectNull, CGRectInfinite, CGRectZero;

static u64 seed = 88172645463325252UL, sum[64];
static u64 any(void) { seed ^= seed << 13, seed ^= seed >> 7, seed ^= seed << 17; return seed; }
static double number(void) { return (double)(long)(any() % 41) - 20 + (any() % 4) * 0.25; }
static R rect(void) {
    u64 k = any() % 40;
    if (k == 0) return CGRectNull;
    if (k == 1) return CGRectZero;
    return (R){{number(), number()}, {number(), number()}};
}
static void add(int n, const void *p, int size) {
    double v;
    for (int i = 0; i < size; i += 8) {
        memcpy(&v, (const char *)p + i, 8);
        if (v != v) v = 12345;                                 /* (one no number is like another) */
        if (v == 0) v = 0;                                     /* (nor does the sign of nothing count) */
        u64 bits;
        memcpy(&bits, &v, 8);
        sum[n] = (sum[n] ^ bits) * 1099511628211UL + 7;
    }
}

int main(int argc, char **argv) {
    const char *names[64];
    int rounds = 1500;
    for (int i = 0; i < rounds; i++) {
        int n = 0;
        R a = rect(), b = any() % 8 ? rect() : a, r;
        P p = {number(), number()}, q = any() % 4 ? (P){number(), number()} : p;
        T t = {number(), number(), number(), number(), number(), number()}, u = any() % 4 ? (T){1, 0, 0, 1, number(), number()} : t;
        double d;
#define NAME(f) names[n] = #f;
#define DO_D(f) NAME(f) d = f(a); add(n++, &d, 8);
#define DO_B(f) NAME(f) d = f(a); add(n++, &d, 8);
#define DO_DD(f) NAME(f) r = f(a, p.x, p.y); add(n++, &r, 32);
#define DO_RR(f) NAME(f) r = f(a, b); add(n++, &r, 32);
#define DO_BB(f) NAME(f) d = f(a, b); add(n++, &d, 8);
        RECT_TO_D(DO_D) RECT_TO_B(DO_B) RECT_DD_R(DO_DD) RECTS_R(DO_RR) RECTS_B(DO_BB)
        NAME(CGRectStandardize) r = CGRectStandardize(a); add(n++, &r, 32);
        NAME(CGRectApplyAffineTransform) r = CGRectApplyAffineTransform((R){p, {q.x, q.y}}, t); add(n++, &r, 32);
        NAME(CGRectContainsPoint) d = CGRectContainsPoint(a, p); add(n++, &d, 8);
        NAME(NSPointInRect) d = NSPointInRect(p, a); add(n++, &d, 8);
        NAME(NSMouseInRect) d = NSMouseInRect(p, a, i & 1); add(n++, &d, 8);
        NAME(CGPointEqualToPoint) d = CGPointEqualToPoint(p, q); add(n++, &d, 8);
        NAME(CGSizeEqualToSize) d = CGSizeEqualToSize(a.s, b.s); add(n++, &d, 8);
        NAME(CGAffineTransformIsIdentity) d = CGAffineTransformIsIdentity(i % 9 ? u : CGAffineTransformIdentity); add(n++, &d, 8);
        NAME(CGAffineTransformEqualToTransform) d = CGAffineTransformEqualToTransform(t, u); add(n++, &d, 8);
        T m;
        NAME(CGAffineTransformMake) m = CGAffineTransformMake(p.x, p.y, q.x, q.y, 1, 2); add(n++, &m, 48);
        NAME(CGAffineTransformTranslate) m = CGAffineTransformTranslate(t, p.x, p.y); add(n++, &m, 48);
        NAME(CGAffineTransformScale) m = CGAffineTransformScale(t, p.x, p.y); add(n++, &m, 48);
        NAME(CGAffineTransformConcat) m = CGAffineTransformConcat(t, u); add(n++, &m, 48);
        NAME(CGAffineTransformInvert) m = CGAffineTransformInvert(u); add(n++, &m, 48);
        NAME(CGPointApplyAffineTransform) P w = CGPointApplyAffineTransform(p, t); add(n++, &w, 16);
        NAME(CGSizeApplyAffineTransform) S z = CGSizeApplyAffineTransform((S){p.x, p.y}, t); add(n++, &z, 16);
        names[n] = 0;
    }
    for (int i = 0; names[i]; i++) printf("%016lx %s\n", sum[i], names[i]);
    return 0;
}

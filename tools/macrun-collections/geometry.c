/* Core Graphics' arithmetic with points, rectangles and transforms, as code that runs with the program: apps call these hundreds of
 * thousands of times, and a call of the Python ones (maclayer/macrun/coregraphics.py, foundation_geometry.py) costs a hundred times
 * what there is to do. Those are still there for a comparison (tests/data/macrun/gui/geometrytest.c with MACLAYER_NO_GEOMETRY=1). */

typedef struct { double x, y; } Point;
typedef struct { double w, h; } Size;
typedef struct { double x, y, w, h; } Rect;             /* (passed and returned as Apple's {origin, size}) */
typedef struct { double a, b, c, d, tx, ty; } Transform;
#define EXPORT __attribute__((visibility("default")))
#define INFINITE __builtin_inf()
#define MIN(a, b) ((b) < (a) ? (b) : (a))               /* (which of the two when one is no number: as Python's) */
#define MAX(a, b) ((b) > (a) ? (b) : (a))

static const Rect nothing = {INFINITE, INFINITE, 0, 0}, zero;

static inline Rect standard(Rect r) {
    if (r.w < 0) r.x += r.w, r.w = -r.w;
    if (r.h < 0) r.y += r.h, r.h = -r.h;
    return r;
}
static inline int is_null(Rect r) { return __builtin_isinf(r.x) || __builtin_isinf(r.y); }

EXPORT double CGRectGetMinX(Rect r) { return standard(r).x; }
EXPORT double CGRectGetMinY(Rect r) { return standard(r).y; }
EXPORT double CGRectGetMaxX(Rect r) { r = standard(r); return r.x + r.w; }
EXPORT double CGRectGetMaxY(Rect r) { r = standard(r); return r.y + r.h; }
EXPORT double CGRectGetMidX(Rect r) { r = standard(r); return r.x + r.w / 2; }
EXPORT double CGRectGetMidY(Rect r) { r = standard(r); return r.y + r.h / 2; }
EXPORT double CGRectGetWidth(Rect r) { return __builtin_fabs(r.w); }
EXPORT double CGRectGetHeight(Rect r) { return __builtin_fabs(r.h); }
EXPORT _Bool CGRectIsNull(Rect r) { return is_null(r); }
EXPORT _Bool CGRectIsEmpty(Rect r) { return is_null(r) || r.w == 0 || r.h == 0; }
EXPORT _Bool CGRectIsInfinite(Rect r) { return r.w >= 1.7e308 || r.h >= 1.7e308; }
EXPORT Rect CGRectStandardize(Rect r) { return standard(r); }
EXPORT Rect CGRectOffset(Rect r, double dx, double dy) { r.x += dx, r.y += dy; return r; }

EXPORT Rect CGRectInset(Rect r, double dx, double dy) {
    r = standard(r);
    if (r.w - 2 * dx < 0 || r.h - 2 * dy < 0) return nothing;
    return (Rect){r.x + dx, r.y + dy, r.w - 2 * dx, r.h - 2 * dy};
}

EXPORT Rect CGRectUnion(Rect a, Rect b) {
    a = standard(a), b = standard(b);
    if (is_null(a)) return b;
    if (is_null(b)) return a;
    double x = MIN(a.x, b.x), y = MIN(a.y, b.y);
    return (Rect){x, y, MAX(a.x + a.w, b.x + b.w) - x, MAX(a.y + a.h, b.y + b.h) - y};
}

EXPORT Rect CGRectIntersection(Rect a, Rect b) {
    a = standard(a), b = standard(b);
    double x = MAX(a.x, b.x), y = MAX(a.y, b.y), right = MIN(a.x + a.w, b.x + b.w), bottom = MIN(a.y + a.h, b.y + b.h);
    if (right < x || bottom < y || is_null(a) || is_null(b)) return nothing;
    return (Rect){x, y, right - x, bottom - y};
}

static inline int crossing(Rect a, Rect b) { return a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h; }

EXPORT _Bool CGRectIntersectsRect(Rect a, Rect b) { return crossing(standard(a), standard(b)); }

EXPORT _Bool CGRectContainsPoint(Rect r, Point p) {
    r = standard(r);
    return r.x <= p.x && p.x < r.x + r.w && r.y <= p.y && p.y < r.y + r.h;
}

static inline int within(Rect a, Rect b) { return a.x <= b.x && a.y <= b.y && b.x + b.w <= a.x + a.w && b.y + b.h <= a.y + a.h; }

EXPORT _Bool CGRectContainsRect(Rect a, Rect b) { return within(standard(a), standard(b)); }

static inline int same(Rect a, Rect b) { return a.x == b.x && a.y == b.y && a.w == b.w && a.h == b.h; }

EXPORT _Bool CGRectEqualToRect(Rect a, Rect b) { return same(standard(a), standard(b)); }
EXPORT _Bool CGPointEqualToPoint(Point a, Point b) { return a.x == b.x && a.y == b.y; }
EXPORT _Bool CGSizeEqualToSize(Size a, Size b) { return a.w == b.w && a.h == b.h; }

/* ---------------------------------------------------------------- transforms */

static const Transform identity = {1, 0, 0, 1, 0, 0};

static inline Transform joined(Transform m, Transform n) {
    return (Transform){m.a * n.a + m.b * n.c, m.a * n.b + m.b * n.d, m.c * n.a + m.d * n.c, m.c * n.b + m.d * n.d,
                       m.tx * n.a + m.ty * n.c + n.tx, m.tx * n.b + m.ty * n.d + n.ty};
}
static inline Point moved(Transform m, double x, double y) { return (Point){m.a * x + m.c * y + m.tx, m.b * x + m.d * y + m.ty}; }

EXPORT Transform CGAffineTransformMake(double a, double b, double c, double d, double tx, double ty) { return (Transform){a, b, c, d, tx, ty}; }
EXPORT Transform CGAffineTransformMakeTranslation(double tx, double ty) { return (Transform){1, 0, 0, 1, tx, ty}; }
EXPORT Transform CGAffineTransformMakeScale(double sx, double sy) { return (Transform){sx, 0, 0, sy, 0, 0}; }
EXPORT Transform CGAffineTransformTranslate(Transform t, double tx, double ty) { return joined((Transform){1, 0, 0, 1, tx, ty}, t); }
EXPORT Transform CGAffineTransformScale(Transform t, double sx, double sy) { return joined((Transform){sx, 0, 0, sy, 0, 0}, t); }
EXPORT Transform CGAffineTransformConcat(Transform a, Transform b) { return joined(a, b); }

EXPORT Transform CGAffineTransformInvert(Transform m) {
    double det = m.a * m.d - m.b * m.c;
    if (det == 0) return m;
    double a = m.d / det, b = -m.b / det, c = -m.c / det, d = m.a / det;
    return (Transform){a, b, c, d, -(m.tx * a + m.ty * c), -(m.tx * b + m.ty * d)};
}

static inline int equal(Transform a, Transform b) {
    return a.a == b.a && a.b == b.b && a.c == b.c && a.d == b.d && a.tx == b.tx && a.ty == b.ty;
}
EXPORT _Bool CGAffineTransformIsIdentity(Transform t) { return equal(t, identity); }
EXPORT _Bool CGAffineTransformEqualToTransform(Transform a, Transform b) { return equal(a, b); }
EXPORT Point CGPointApplyAffineTransform(Point p, Transform t) { return moved(t, p.x, p.y); }
EXPORT Size CGSizeApplyAffineTransform(Size s, Transform t) { return (Size){t.a * s.w + t.c * s.h, t.b * s.w + t.d * s.h}; }

EXPORT Rect CGRectApplyAffineTransform(Rect r, Transform t) {
    r = standard(r);
    Point p[4] = {moved(t, r.x, r.y), moved(t, r.x + r.w, r.y), moved(t, r.x + r.w, r.y + r.h), moved(t, r.x, r.y + r.h)};
    Point low = p[0], high = p[0];
    for (int i = 1; i < 4; i++) {
        low.x = MIN(low.x, p[i].x), low.y = MIN(low.y, p[i].y);
        high.x = MAX(high.x, p[i].x), high.y = MAX(high.y, p[i].y);
    }
    return (Rect){low.x, low.y, high.x - low.x, high.y - low.y};
}

/* ---------------------------------------------------------------- Foundation's, which see empty rectangles a little differently */

static inline int empty(Rect r) { return !(r.w > 0 && r.h > 0); }

EXPORT Rect NSInsetRect(Rect r, double dx, double dy) { return (Rect){r.x + dx, r.y + dy, r.w - 2 * dx, r.h - 2 * dy}; }
EXPORT Rect NSOffsetRect(Rect r, double dx, double dy) { r.x += dx, r.y += dy; return r; }

EXPORT Rect NSUnionRect(Rect a, Rect b) {
    if (empty(a)) return b;
    if (empty(b)) return a;
    double x = MIN(a.x, b.x), y = MIN(a.y, b.y);
    return (Rect){x, y, MAX(a.x + a.w, b.x + b.w) - x, MAX(a.y + a.h, b.y + b.h) - y};
}

EXPORT Rect NSIntersectionRect(Rect a, Rect b) {
    double x = MAX(a.x, b.x), y = MAX(a.y, b.y), right = MIN(a.x + a.w, b.x + b.w), bottom = MIN(a.y + a.h, b.y + b.h);
    if (right <= x || bottom <= y) return zero;
    return (Rect){x, y, right - x, bottom - y};
}

EXPORT _Bool NSIntersectsRect(Rect a, Rect b) { return !empty(a) && !empty(b) && crossing(a, b); }
EXPORT _Bool NSContainsRect(Rect a, Rect b) { return !empty(b) && within(a, b); }
EXPORT _Bool NSPointInRect(Point p, Rect r) { return r.x <= p.x && p.x < r.x + r.w && r.y <= p.y && p.y < r.y + r.h; }
EXPORT _Bool NSMouseInRect(Point p, Rect r, _Bool flipped) {
    return r.x <= p.x && p.x < r.x + r.w && (flipped ? r.y <= p.y && p.y < r.y + r.h : r.y < p.y && p.y <= r.y + r.h);
}
EXPORT _Bool NSIsEmptyRect(Rect r) { return empty(r); }
EXPORT _Bool NSEqualRects(Rect a, Rect b) { return same(a, b); }
EXPORT _Bool NSEqualPoints(Point a, Point b) { return a.x == b.x && a.y == b.y; }
EXPORT _Bool NSEqualSizes(Size a, Size b) { return a.w == b.w && a.h == b.h; }

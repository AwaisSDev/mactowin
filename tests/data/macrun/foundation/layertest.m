/* Core Animation: a layer's geometry, key paths, the tree, what it draws, animations and transactions. */
#import "FoundationMini.h"
#include <stdio.h>
#include <string.h>

typedef double CGFloat_;
typedef struct { double x, y; } P2;
typedef struct { double width, height; } S2;
typedef struct { P2 origin; S2 size; } R4;
typedef struct { double m[16]; } T3;
typedef struct { double a, b, c, d, tx, ty; } A2;
typedef void *CGRef;

extern CGRef CGColorSpaceCreateDeviceRGB(void);
extern CGRef CGBitmapContextCreate(void *, unsigned long, unsigned long, unsigned long, unsigned long, CGRef, unsigned);
extern CGRef CGColorCreateGenericRGB(double, double, double, double);
extern const double *CGColorGetComponents(CGRef);
extern void CGContextSetRGBFillColor(CGRef, double, double, double, double);
extern void CGContextFillRect(CGRef, R4);
extern CGRef CGPathCreateWithRect(R4, const void *);
extern CGRef CGBitmapContextCreateImage(CGRef);
extern T3 CATransform3DMakeRotation(double, double, double, double);
extern T3 CATransform3DMakeScale(double, double, double);
extern const T3 CATransform3DIdentity;
extern NSString *const kCAGravityBottomLeft, *const kCAMediaTimingFunctionLinear, *const kCAFillModeForwards;

@interface NSObject (Kv)
- (id)valueForKeyPath:(NSString *)k;
- (void)setValue:(id)v forKeyPath:(NSString *)k;
- (id)valueForKey:(NSString *)k;
- (void)setValue:(id)v forKey:(NSString *)k;
- (NSString *)description;
@end
@interface NSNumber (Kv)
+ (NSNumber *)numberWithDouble:(double)d;
- (double)doubleValue;
@end
@interface NSArray (Kv)
+ (instancetype)arrayWithObjects:(const id [])o count:(NSUInteger)n;
- (NSUInteger)count;
@end
@interface NSDate (Kv)
+ (NSDate *)dateWithTimeIntervalSinceNow:(double)s;
@end
@interface NSRunLoop (Kv)
+ (NSRunLoop *)currentRunLoop;
- (void)runUntilDate:(NSDate *)d;
@end
@interface NSString (Kv)
- (BOOL)isEqualToString:(NSString *)s;
@end

@interface CALayer : NSObject
+ (instancetype)layer;
@property R4 bounds, frame;
@property P2 position, anchorPoint;
@property T3 transform;
@property A2 affineTransform;
@property double cornerRadius, borderWidth, zPosition, contentsScale;
@property float opacity;
@property (getter=isHidden) BOOL hidden;
@property BOOL masksToBounds;
@property (getter=isGeometryFlipped) BOOL geometryFlipped;
@property CGRef backgroundColor, borderColor;
@property (strong) id contents;
@property (copy) NSString *contentsGravity, *name;
@property (weak) id delegate;
@property (strong) CALayer *mask;
@property (readonly) CALayer *superlayer;
@property (copy) NSArray *sublayers;
- (void)addSublayer:(CALayer *)l;
- (void)insertSublayer:(CALayer *)l below:(CALayer *)o;
- (void)removeFromSuperlayer;
- (void)renderInContext:(CGRef)c;
- (void)setNeedsDisplay;
- (void)setNeedsLayout;
- (void)drawInContext:(CGRef)c;
- (P2)convertPoint:(P2)p toLayer:(CALayer *)l;
- (CALayer *)hitTest:(P2)p;
- (void)addAnimation:(id)a forKey:(NSString *)k;
- (id)animationForKey:(NSString *)k;
- (void)removeAnimationForKey:(NSString *)k;
- (instancetype)presentationLayer;
- (void)layoutSublayers;
@end
@interface CAShapeLayer : CALayer
@property CGRef path, fillColor, strokeColor;
@property double lineWidth;
@end
@interface CAGradientLayer : CALayer
@property (copy) NSArray *colors;
@property P2 startPoint, endPoint;
@end
@interface CAReplicatorLayer : CALayer
@property long instanceCount;
@property T3 instanceTransform;
@end
@interface CAMediaTimingFunction : NSObject
+ (instancetype)functionWithName:(NSString *)n;
@end
@interface CAAnimation : NSObject
+ (instancetype)animation;
@property double duration;
@property float repeatCount;
@property BOOL autoreverses;
@property (getter=isRemovedOnCompletion) BOOL removedOnCompletion;
@property (strong) CAMediaTimingFunction *timingFunction;
@property (strong) id delegate;
@property (copy) NSString *fillMode;
@end
@interface CABasicAnimation : CAAnimation
+ (instancetype)animationWithKeyPath:(NSString *)k;
@property (strong) id fromValue, toValue;
@end
@interface CAKeyframeAnimation : CAAnimation
+ (instancetype)animationWithKeyPath:(NSString *)k;
@property (copy) NSArray *values, *keyTimes;
@end
@interface CASpringAnimation : CABasicAnimation
@property double damping;
@property (readonly) double settlingDuration;
@end
@interface CAAnimationGroup : CAAnimation
@property (copy) NSArray *animations;
@end
@interface CATransaction : NSObject
+ (void)begin;
+ (void)commit;
+ (void)setDisableActions:(BOOL)b;
+ (void)setCompletionBlock:(void (^)(void))b;
@end

static R4 rect(double x, double y, double w, double h) { return (R4){{x, y}, {w, h}}; }
static void show(const char *what, R4 r) { printf("%s %g,%g %gx%g\n", what, r.origin.x, r.origin.y, r.size.width, r.size.height); }
static NSNumber *num(double d) { return [NSNumber numberWithDouble:d]; }

static unsigned char pixels[40 * 40 * 4];
static CGRef canvas(void) {
    memset(pixels, 0, sizeof pixels);
    return CGBitmapContextCreate(pixels, 40, 40, 8, 160, CGColorSpaceCreateDeviceRGB(), 1);
}
/* a pixel, y from the bottom, as a letter: the strongest colour, capital when opaque */
static char at(int x, int y) {
    unsigned char *p = pixels + 4 * (40 * (39 - y) + x);
    if (p[3] < 20) return '.';
    char c = p[0] > 100 && p[1] > 100 && p[2] > 100 ? 'w' : p[0] > p[1] && p[0] > p[2] ? 'r' : p[1] > p[2] ? 'g' : p[2] ? 'b' : 'k';
    return p[3] > 240 ? c - 32 : c;
}
static void row(const char *what, int y) {
    printf("%s ", what);
    for (int x = 1; x < 40; x += 3) printf("%c", at(x, y));
    printf("\n");
}
static CALayer *box(double x, double y, double w, double h, double r, double g, double b) {
    CALayer *l = [CALayer layer];
    l.frame = rect(x, y, w, h);
    l.backgroundColor = CGColorCreateGenericRGB(r, g, b, 1);
    return l;
}

@interface Level : CALayer
@property double level;
@end
@implementation Level
@dynamic level;
+ (BOOL)needsDisplayForKey:(NSString *)k { return [k isEqualToString:@"level"]; }
- (void)drawInContext:(CGRef)c {
    CGContextSetRGBFillColor(c, 0, 1, 0, 1);
    CGContextFillRect(c, rect(0, 0, self.level, 10));
}
- (void)layoutSublayers { printf("laid out %g wide\n", self.bounds.size.width); }
@end

@interface Watch : NSObject
@end
@implementation Watch
- (void)animationDidStart:(CAAnimation *)a { printf("started %g\n", a.duration); }
- (void)animationDidStop:(CAAnimation *)a finished:(BOOL)f { printf("stopped %g, finished %d\n", a.duration, f); }
@end

static void pass(double seconds) { [[NSRunLoop currentRunLoop] runUntilDate:[NSDate dateWithTimeIntervalSinceNow:seconds]]; }

int main(void) {
    @autoreleasepool {
        CALayer *root = [CALayer layer], *a = [CALayer layer];
        root.frame = rect(0, 0, 40, 40);
        a.frame = rect(10, 20, 100, 50);
        show("frame", a.frame); show("bounds", a.bounds);
        printf("position %g,%g opacity %g scale %g hidden %d\n", a.position.x, a.position.y, a.opacity, a.contentsScale, a.hidden);
        a.anchorPoint = (P2){0, 0};
        show("moved", a.frame);
        a.transform = CATransform3DMakeRotation(3.14159265358979 / 2, 0, 0, 1);
        show("turned", a.frame);
        printf("angle %.4f\n", [[a valueForKeyPath:@"transform.rotation.z"] doubleValue]);
        [a setValue:num(2) forKeyPath:@"transform.scale"];
        printf("scaled %.2f, still %.4f\n", a.affineTransform.b, [[a valueForKeyPath:@"transform.rotation"] doubleValue]);
        a.transform = CATransform3DIdentity;
        [a setValue:num(7) forKeyPath:@"position.x"];
        [a setValue:num(30) forKeyPath:@"bounds.size.width"];
        [a setValue:@"mine" forKey:@"anything"];
        show("by key", a.frame);
        printf("%s %g\n", [[a valueForKey:@"anything"] UTF8String], CGColorGetComponents(CGColorCreateGenericRGB(0.5, 0, 0, 1))[0]);

        CALayer *red = box(0, 0, 20, 40, 1, 0, 0), *blue = box(10, 10, 20, 20, 0, 0, 1), *green = box(5, 5, 30, 4, 0, 1, 0);
        [root addSublayer:red]; [root addSublayer:blue];
        [blue addSublayer:green];
        CGRef c = canvas();
        [root renderInContext:c];
        row("tree", 5); row("    ", 16); row("    ", 25);
        blue.masksToBounds = YES; red.zPosition = 1; red.opacity = 0.5;
        c = canvas(); [root renderInContext:c];
        row("clip", 16); row("    ", 25);
        P2 p = [green convertPoint:(P2){1, 1} toLayer:root];
        printf("%g,%g hit %d %d\n", p.x, p.y, [root hitTest:(P2){25, 17}] == green, [root hitTest:(P2){3, 3}] == red);
        [red removeFromSuperlayer]; green.hidden = YES;
        printf("%d under root, %d\n", (int)root.sublayers.count, red.superlayer == nil);
        blue.geometryFlipped = YES; green.hidden = NO;         /* green counts from the top now */
        blue.cornerRadius = 8; blue.borderWidth = 3; blue.borderColor = CGColorCreateGenericRGB(1, 0, 0, 1);
        c = canvas(); [root renderInContext:c];
        row("flip", 28); row("    ", 23); row("    ", 20); row("    ", 10);

        CAShapeLayer *shape = [CAShapeLayer layer];
        shape.path = CGPathCreateWithRect(rect(5, 5, 30, 10), 0);
        shape.fillColor = 0; shape.strokeColor = CGColorCreateGenericRGB(0, 0, 1, 1); shape.lineWidth = 4;
        CAGradientLayer *shade = [CAGradientLayer layer];
        shade.frame = rect(0, 20, 40, 10);
        id two[] = {(__bridge id)CGColorCreateGenericRGB(1, 0, 0, 1), (__bridge id)CGColorCreateGenericRGB(0, 0, 1, 1)};
        shade.colors = [NSArray arrayWithObjects:two count:2];
        shade.startPoint = (P2){0, 0.5}; shade.endPoint = (P2){1, 0.5};
        CAReplicatorLayer *many = [CAReplicatorLayer layer];
        many.bounds = rect(0, 0, 40, 40); many.position = (P2){20, 20};
        many.instanceCount = 3; many.instanceTransform = (T3){{1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 12, 0, 0, 1}};
        [many addSublayer:box(2, 34, 5, 5, 0, 1, 0)];
        id three[] = {shape, shade, many};
        root.sublayers = [NSArray arrayWithObjects:three count:3];
        c = canvas(); [root renderInContext:c];
        row("line", 5); row("    ", 10); row("shade", 25); row("many", 36);

        Level *own = [Level layer];
        own.frame = rect(0, 0, 40, 10); own.level = 25;
        CALayer *hole = box(8, 0, 12, 10, 0, 0, 0);
        own.mask = hole;
        c = canvas(); [own renderInContext:c];
        row("own", 5);
        c = canvas(); CGContextSetRGBFillColor(c, 0, 0, 1, 1); CGContextFillRect(c, rect(0, 0, 20, 20));
        CALayer *picture = [CALayer layer];
        picture.contents = (__bridge_transfer id)CGBitmapContextCreateImage(c);
        picture.bounds = rect(0, 0, 20, 20); picture.position = (P2){10, 10};
        CGRef d = canvas(); [picture renderInContext:d];
        row("small", 5); row("     ", 15);
        picture.contentsGravity = kCAGravityBottomLeft; picture.masksToBounds = YES;
        d = canvas(); [picture renderInContext:d];
        row("whole", 15);

        Watch *w = [Watch new];
        CABasicAnimation *move = [CABasicAnimation animationWithKeyPath:@"position.x"];
        move.fromValue = num(0); move.toValue = num(100); move.duration = 2; move.delegate = w;
        move.timingFunction = [CAMediaTimingFunction functionWithName:kCAMediaTimingFunctionLinear];
        [blue addAnimation:move forKey:@"move"];
        printf("running %d, model %g\n", [blue animationForKey:@"move"] != nil, blue.position.x);
        pass(0.5);
        double x = blue.presentationLayer.position.x;
        printf("a quarter on: %d\n", x > 20 && x < 40 ? 1 : (int)x);
        pass(2);
        printf("running %d, at %g\n", [blue animationForKey:@"move"] != nil, blue.presentationLayer.position.x);
        CAKeyframeAnimation *keys = [CAKeyframeAnimation animationWithKeyPath:@"opacity"];
        id v[] = {num(0), num(0.5), num(0.25)}, t[] = {num(0), num(0.1), num(1)};
        keys.values = [NSArray arrayWithObjects:v count:3]; keys.keyTimes = [NSArray arrayWithObjects:t count:3];
        keys.duration = 0.1; keys.removedOnCompletion = NO; keys.fillMode = kCAFillModeForwards;
        [CATransaction begin];
        [CATransaction setCompletionBlock:^{ printf("all done\n"); }];
        [blue addAnimation:keys forKey:@"fade"];
        [CATransaction commit];
        pass(0.3);
        printf("stays at %g, model %g\n", blue.presentationLayer.opacity, blue.opacity);
        CASpringAnimation *spring = [CASpringAnimation animationWithKeyPath:@"transform.scale"];
        spring.damping = 20;
        printf("settles in %d ms\n", (int)(spring.settlingDuration * 1000));
        move.duration = 5;
        [blue addAnimation:move forKey:nil];
        [blue addAnimation:move forKey:@"again"];
        pass(0.05);
        [blue removeAnimationForKey:@"again"];
    }
    return 0;
}

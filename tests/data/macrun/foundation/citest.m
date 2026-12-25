/* Core Image: colours, pictures and filters, by the pixels they give. */
#import "FoundationMini.h"
extern int printf(const char *, ...);
typedef struct { double x, y, w, h; } Rect;
typedef struct { double a, b, c, d, tx, ty; } Transform;
@interface NSObject (Ci)
+ (id)colorWithRed:(double)r green:(double)g blue:(double)b alpha:(double)a;
+ (id)imageWithColor:(id)c;
+ (id)filterWithName:(NSString *)n;
+ (id)filterWithName:(NSString *)n keysAndValues:(id)k, ...;
+ (id)contextWithOptions:(id)o;
+ (id)vectorWithX:(double)x Y:(double)y Z:(double)z W:(double)w;
+ (NSNumber *)numberWithDouble:(double)d;
- (id)imageByCroppingToRect:(Rect)r;
- (id)imageByApplyingTransform:(Transform)t;
- (id)imageByCompositingOverImage:(id)i;
- (id)imageByClampingToExtent;
- (Rect)extent;
- (id)outputImage;
- (void)setValue:(id)v forKey:(NSString *)k;
- (id)valueForKey:(NSString *)k;
- (id)inputKeys;
- (NSUInteger)count;
- (void)render:(id)i toBitmap:(void *)p rowBytes:(long)n bounds:(Rect)r format:(int)f colorSpace:(id)s;
- (NSString *)stringRepresentation;
- (id)dataUsingEncoding:(NSUInteger)e;
@end
@interface CIColor : NSObject @end
@interface CIImage : NSObject @end
@interface CIFilter : NSObject @end
@interface CIContext : NSObject @end
@interface CIVector : NSObject @end
extern const int kCIFormatRGBA8;
extern NSString *const kCIInputImageKey, *const kCIInputRadiusKey;

static id context;
static void show(const char *what, id image, int x, int y) {
    unsigned char p[4] = { 0 };
    [(NSObject *)context render:image toBitmap:p rowBytes:4 bounds:(Rect){ x, y, 1, 1 } format:kCIFormatRGBA8 colorSpace:nil];
    printf("%s (%d,%d): %d %d %d %d\n", what, x, y, p[0], p[1], p[2], p[3]);
}
static id color(double r, double g, double b, double a) { return [CIColor colorWithRed:r green:g blue:b alpha:a]; }
static id box(id c, double x, double y, double w, double h) { return [[CIImage imageWithColor:c] imageByCroppingToRect:(Rect){ x, y, w, h }]; }

int main(void) { @autoreleasepool {
    context = [CIContext contextWithOptions:nil];
    printf("colour: %s\n", [[color(1, 0.5, 0, 1) stringRepresentation] UTF8String]);
    id red = box(color(1, 0, 0, 1), 0, 0, 10, 10), blue = box(color(0, 0, 1, 0.5), 5, 5, 10, 10);
    id both = [blue imageByCompositingOverImage:red];
    Rect e = [(NSObject *)both extent];
    printf("extent: %g %g %g %g\n", e.x, e.y, e.w, e.h);
    show("red", both, 2, 2); show("mixed", both, 7, 7); show("blue", both, 12, 12); show("none", both, 12, 2);
    id big = [red imageByApplyingTransform:(Transform){ 2, 0, 0, 3, 4, 5 }];
    e = [(NSObject *)big extent];
    printf("moved: %g %g %g %g\n", e.x, e.y, e.w, e.h);
    show("inside", big, 20, 30); show("outside", big, 3, 10);
    show("clamped", [red imageByClampingToExtent], -50, 70);
    id f = [CIFilter filterWithName:@"CIColorInvert"];
    [f setValue:red forKey:kCIInputImageKey];
    show("inverted", [f outputImage], 5, 5);
    id blur = [CIFilter filterWithName:@"CIGaussianBlur" keysAndValues:kCIInputImageKey, red, kCIInputRadiusKey, [NSNumber numberWithDouble:2.0], nil];
    e = [(NSObject *)[blur outputImage] extent];
    printf("blurred: %g %g %g %g, %lu inputs\n", e.x, e.y, e.w, e.h, [(NSObject *)[blur inputKeys] count]);
    unsigned char edge[4];
    [(NSObject *)context render:[blur outputImage] toBitmap:edge rowBytes:4 bounds:(Rect){ -1, 5, 1, 1 } format:kCIFormatRGBA8 colorSpace:nil];
    printf("its edge is half there: %d\n", edge[3] > 60 && edge[3] < 140);
    id m = [CIFilter filterWithName:@"CIColorMatrix"];
    [m setValue:box(color(0.2, 0.4, 0.6, 1), 0, 0, 4, 4) forKey:@"inputImage"];
    [m setValue:[CIVector vectorWithX:0 Y:0 Z:1 W:0] forKey:@"inputRVector"];
    [m setValue:[CIVector vectorWithX:1 Y:0 Z:0 W:0] forKey:@"inputBVector"];
    show("swapped", [m outputImage], 1, 1);
    id gray = [CIFilter filterWithName:@"CIColorControls"];
    [gray setValue:red forKey:@"inputImage"];
    [gray setValue:[NSNumber numberWithDouble:0] forKey:@"inputSaturation"];
    show("gray", [gray outputImage], 1, 1);
    id qr = [CIFilter filterWithName:@"CIQRCodeGenerator"];
    [qr setValue:[@"https://example.com" dataUsingEncoding:4] forKey:@"inputMessage"];
    [qr setValue:@"M" forKey:@"inputCorrectionLevel"];
    e = [(NSObject *)[qr outputImage] extent];
    printf("code: %g x %g\n", e.w, e.h);
    show("its corner", [qr outputImage], 1, 1); show("its margin", [qr outputImage], 0, 0);
    printf("no such filter: %d\n", [CIFilter filterWithName:@"CINoSuchThing"] == nil);
} return 0; }

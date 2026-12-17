/* Custom drawing with CoreGraphics and CoreText: a -drawRect: that paints shapes through a CGContext
 * (paths, arcs, transforms, save/restore) and lays out text with CTLine and CTFramesetter.
 * Built as an arm64 macOS app. */
#import "AppKitMini.h"
#import "QuartzMini.h"

@interface Canvas : NSView
@end

@implementation Canvas
- (void)drawRect:(NSRect)dirty {
    CGContextRef ctx = [NSGraphicsContext currentContext].CGContext;
    CGRect bounds = CGRectMake(0, 0, self.bounds.size.width, self.bounds.size.height);

    CGContextSetRGBFillColor(ctx, 0.10, 0.12, 0.20, 1.0);            /* background */
    CGContextFillRect(ctx, bounds);

    CGContextSetRGBFillColor(ctx, 0.90, 0.20, 0.20, 1.0);            /* red circle */
    CGContextFillEllipseInRect(ctx, CGRectMake(30, 150, 100, 100));

    CGContextSetRGBFillColor(ctx, 0.20, 0.80, 0.30, 1.0);            /* green triangle */
    CGContextBeginPath(ctx);
    CGContextMoveToPoint(ctx, 160, 150);
    CGContextAddLineToPoint(ctx, 260, 150);
    CGContextAddLineToPoint(ctx, 210, 250);
    CGContextClosePath(ctx);
    CGContextFillPath(ctx);

    CGContextSaveGState(ctx);                                          /* blue square, rotated 45 degrees */
    CGContextTranslateCTM(ctx, 335, 200);
    CGContextRotateCTM(ctx, 0.785398);
    CGContextSetRGBFillColor(ctx, 0.25, 0.45, 0.95, 1.0);
    CGContextFillRect(ctx, CGRectMake(-35, -35, 70, 70));
    CGContextRestoreGState(ctx);

    CGContextSetRGBStrokeColor(ctx, 1.0, 0.80, 0.10, 1.0);           /* yellow arc */
    CGContextSetLineWidth(ctx, 6);
    CGContextBeginPath(ctx);
    CGContextAddArc(ctx, 80, 200, 64, 0, 3.14159, 0);
    CGContextStrokePath(ctx);

    CGMutablePathRef frame = CGPathCreateMutable();                    /* white outline from a CGPath */
    CGPathAddRect(frame, NULL, CGRectInset(bounds, 8, 8));
    CGContextSetRGBStrokeColor(ctx, 1.0, 1.0, 1.0, 1.0);
    CGContextSetLineWidth(ctx, 2);
    CGContextAddPath(ctx, frame);
    CGContextStrokePath(ctx);
    CGPathRelease(frame);

    CTFontRef font = CTFontCreateWithName(CFSTR("Helvetica-Bold"), 22, NULL);   /* a line of text */
    CGColorRef white = CGColorCreateGenericRGB(1, 1, 1, 1);
    const void *keys[] = {kCTFontAttributeName, kCTForegroundColorAttributeName};
    const void *values[] = {font, white};
    CFDictionaryRef attrs = CFDictionaryCreate(NULL, keys, values, 2, &kCFTypeDictionaryKeyCallBacks,
                                               &kCFTypeDictionaryValueCallBacks);
    CFAttributedStringRef title = CFAttributedStringCreate(NULL, CFSTR("Quartz on Windows"), attrs);
    CTLineRef line = CTLineCreateWithAttributedString(title);
    CGFloat ascent = 0, descent = 0;
    double width = CTLineGetTypographicBounds(line, &ascent, &descent, NULL);
    CGContextSetTextPosition(ctx, 24, 90);
    CTLineDraw(line, ctx);

    CTFontRef small = CTFontCreateWithName(CFSTR("Helvetica"), 13, NULL);     /* a wrapped paragraph */
    const void *values2[] = {small, white};
    CFDictionaryRef attrs2 = CFDictionaryCreate(NULL, keys, values2, 2, &kCFTypeDictionaryKeyCallBacks,
                                                &kCFTypeDictionaryValueCallBacks);
    CFAttributedStringRef para = CFAttributedStringCreate(NULL,
        CFSTR("CoreText lays out this paragraph and wraps it inside a frame."), attrs2);
    CTFramesetterRef setter = CTFramesetterCreateWithAttributedString(para);
    CGMutablePathRef box = CGPathCreateMutable();
    CGPathAddRect(box, NULL, CGRectMake(24, 14, 380, 50));
    CTFrameRef textFrame = CTFramesetterCreateFrame(setter, (CFRange){0, 0}, box, NULL);
    CTFrameDraw(textFrame, ctx);

    static int logged;
    if (!logged++)
        NSLog(@"title width %d, ascent %d", (int)width, (int)ascent);
    CFRelease(line); CFRelease(title); CFRelease(attrs); CFRelease(attrs2); CFRelease(para);
    CFRelease(setter); CFRelease(textFrame); CGPathRelease(box); CGColorRelease(white);
    CFRelease(font); CFRelease(small);
}
@end

@interface AppDelegate : NSObject <NSApplicationDelegate>
@property (strong) NSWindow *window;
@end

@implementation AppDelegate
- (void)applicationDidFinishLaunching:(NSNotification *)note {
    self.window = [[NSWindow alloc] initWithContentRect:NSMakeRect(0, 0, 420, 300)
                                              styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskClosable
                                                backing:NSBackingStoreBuffered
                                                  defer:NO];
    self.window.title = @"Quartz";
    self.window.contentView = [[Canvas alloc] initWithFrame:NSMakeRect(0, 0, 420, 300)];
    [self.window center];
    [self.window makeKeyAndOrderFront:nil];
}

- (BOOL)applicationShouldTerminateAfterLastWindowClosed:(NSApplication *)app {
    return YES;
}
@end

int main(int argc, const char **argv) {
    @autoreleasepool {
        NSApplication *app = [NSApplication sharedApplication];
        AppDelegate *delegate = [AppDelegate new];
        app.delegate = delegate;
        [app run];
    }
    return 0;
}

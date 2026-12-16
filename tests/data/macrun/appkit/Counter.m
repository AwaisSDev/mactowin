/* A small, ordinary AppKit app: window, label, button with target/action, a custom view that
 * draws itself, a timer, ARC properties and string formatting. Built as an arm64 macOS app. */
#import "AppKitMini.h"

@interface DotsView : NSView
@property (nonatomic) NSInteger count;
@end

@implementation DotsView
- (void)drawRect:(NSRect)dirty {
    [[NSColor colorWithCalibratedRed:0.13 green:0.16 blue:0.22 alpha:1.0] setFill];
    NSRectFill(self.bounds);
    [[NSColor systemOrangeColor] setFill];
    for (NSInteger i = 0; i < self.count; i++) {
        NSBezierPath *dot = [NSBezierPath bezierPathWithOvalInRect:NSMakeRect(12 + 34 * i, 14, 26, 26)];
        [dot fill];
    }
}
@end

@interface AppDelegate : NSObject <NSApplicationDelegate>
@property (strong) NSWindow *window;
@property (strong) NSTextField *label;
@property (strong) DotsView *dots;
@property NSInteger clicks;
@end

@implementation AppDelegate
- (void)applicationDidFinishLaunching:(NSNotification *)note {
    self.window = [[NSWindow alloc] initWithContentRect:NSMakeRect(0, 0, 440, 230)
                                              styleMask:NSWindowStyleMaskTitled | NSWindowStyleMaskClosable |
                                                        NSWindowStyleMaskMiniaturizable
                                                backing:NSBackingStoreBuffered
                                                  defer:NO];
    self.window.title = @"Counter - a macOS AppKit app";

    self.label = [NSTextField labelWithString:@"Not clicked yet"];
    self.label.font = [NSFont boldSystemFontOfSize:18];
    self.label.frame = NSMakeRect(20, 176, 400, 30);

    NSButton *button = [NSButton buttonWithTitle:@"Click me" target:self action:@selector(clicked:)];
    button.frame = NSMakeRect(20, 124, 140, 36);
    NSButton *reset = [NSButton buttonWithTitle:@"Reset" target:self action:@selector(reset:)];
    reset.frame = NSMakeRect(172, 124, 100, 36);

    self.dots = [[DotsView alloc] initWithFrame:NSMakeRect(20, 20, 400, 54)];

    NSView *content = self.window.contentView;
    [content addSubview:self.label];
    [content addSubview:button];
    [content addSubview:reset];
    [content addSubview:self.dots];
    [self.window center];
    [self.window makeKeyAndOrderFront:nil];
    [NSApp activateIgnoringOtherApps:YES];
    NSLog(@"%@ launched with %ld subviews", [[NSProcessInfo processInfo] processName], (long)4);
}

- (void)update {
    self.label.stringValue = self.clicks == 1 ? @"Clicked once"
                                              : [NSString stringWithFormat:@"Clicked %ld times", (long)self.clicks];
    self.dots.count = self.clicks;
    [self.dots setNeedsDisplay:YES];
}

- (void)clicked:(id)sender {
    self.clicks += 1;
    [self update];
}

- (void)reset:(id)sender {
    self.clicks = 0;
    [self update];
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
        [app setActivationPolicy:NSApplicationActivationPolicyRegular];
        [app run];
    }
    return 0;
}

// GUI tests: guitest <name> puts up a window; the GUI script of the test drives it and the output says
// what the program saw.
#include "guitest.h"

static NSWindow *win;
static NSView *root;

static NSTextField *field(CGFloat y, NSString *text, id delegate) {
    NSTextField *f = [[NSTextField alloc] initWithFrame:NSMakeRect(20, y, 200, 22)];
    f.stringValue = text;
    f.delegate = delegate;
    [root addSubview:f];
    return f;
}

// ---------------------------------------------------------------- fields: editing, focus, keys, bindings
@interface Model : NSObject
@property (copy) NSString *name;
@property (strong) NSNumber *on;
@end
@implementation Model @end

@interface Fields : NSObject <NSApplicationDelegate>
@property (strong) NSTextField *one, *two, *three;
@property (strong) Model *model;
@end
@implementation Fields
- (void)start {
    self.one = field(200, @"first", self);
    self.two = field(170, @"second", self);
    self.three = field(140, @"", nil);
    self.two.target = self;
    self.two.action = @selector(entered:);
    self.model = [Model new];
    self.model.name = @"bound";
    self.model.on = [NSNumber numberWithBool:YES];
    [self.three bind:@"value" toObject:self.model withKeyPath:@"name" options:nil];
    NSButton *check = [NSButton checkboxWithTitle:@"On" target:nil action:0];
    check.frame = NSMakeRect(20, 110, 100, 18);
    [root addSubview:check];
    [check bind:@"value" toObject:self.model withKeyPath:@"on" options:nil];
    NSButton *ok = [NSButton buttonWithTitle:@"OK" target:self action:@selector(ok:)];
    ok.frame = NSMakeRect(20, 60, 100, 32);
    ok.keyEquivalent = @"\r";
    [root addSubview:ok];
    say(@"bound %@ state %ld", self.three.stringValue, check.state);
    [win makeFirstResponder:self.one];
    NSText *editor = (NSText *)[win firstResponder];
    say(@"editor %d is text %d delegate chain %d selected %lu+%lu", editor == [self.one currentEditor],
        [editor isKindOfClass:[NSText class]], [editor nextResponder] == self.one, editor.selectedRange.location,
        editor.selectedRange.length);
}
- (void)controlTextDidBeginEditing:(NSNotification *)n { say(@"begin %@", [[n object] stringValue]); }
- (void)controlTextDidChange:(NSNotification *)n { say(@"change %@", [[n object] stringValue]); }
- (void)controlTextDidEndEditing:(NSNotification *)n {
    say(@"end %@ movement %ld", [[n object] stringValue],
        [[[n userInfo] objectForKey:@"NSTextMovement"] integerValue]);
}
- (BOOL)control:(NSControl *)c textView:(NSText *)t doCommandBySelector:(SEL)s {
    if (s == @selector(moveUp:)) {
        say(@"up in %@ at %lu", t.string, t.selectedRange.location);
        t.string = @"history";
        return YES;
    }
    return NO;
}
- (void)moveUp:(id)s {}
- (void)entered:(NSControl *)s { say(@"entered %@", s.stringValue); }
- (void)ok:(id)s { say(@"ok, model %@ %@", self.model.name, self.model.on); }
- (void)about:(id)s { say(@"about"); }
@end

// ---------------------------------------------------------------- mouse: events in a program's own view
@interface Pad : NSView @end
@implementation Pad
- (BOOL)acceptsFirstResponder { return YES; }
- (BOOL)isFlipped { return YES; }
- (void)drawRect:(NSRect)r { [[NSColor whiteColor] set]; NSRectFill(self.bounds); }
- (NSPoint)at:(NSEvent *)e { return [self convertPoint:e.locationInWindow fromView:nil]; }
- (void)mouseDown:(NSEvent *)e {
    NSPoint p = [self at:e];
    say(@"down %g,%g clicks %ld", p.x, p.y, e.clickCount);
}
- (void)mouseDragged:(NSEvent *)e { NSPoint p = [self at:e]; say(@"drag %g,%g", p.x, p.y); }
- (void)mouseUp:(NSEvent *)e { NSPoint p = [self at:e]; say(@"up %g,%g", p.x, p.y); }
- (void)scrollWheel:(NSEvent *)e { say(@"wheel"); }
- (void)keyDown:(NSEvent *)e {
    say(@"key %@ code %d shift %d", e.characters, e.keyCode, (e.modifierFlags & NSShiftKeyMask) != 0);
}
@end
@interface Mouse : NSObject <NSApplicationDelegate> @end
@implementation Mouse
- (void)start { [root addSubview:[[Pad alloc] initWithFrame:NSMakeRect(50, 50, 200, 100)]]; }
- (void)about:(id)s { say(@"about"); }
@end

// ----------------------------------------------------------------
@interface Tests : NSObject @end
@implementation Tests @end

extern Class objc_getClass(const char *);

int main(int argc, const char **argv) {
    NSApplication *app = [NSApplication sharedApplication];
    char name[32] = {0};
    strncpy(name, argc > 1 ? argv[1] : "fields", 31);
    if (name[0] >= 'a') name[0] -= 32;
    win = [[NSWindow alloc] initWithContentRect:NSMakeRect(100, 100, 400, 300) styleMask:15
                                        backing:NSBackingStoreBuffered defer:NO];
    win.title = [NSString stringWithUTF8String:name];
    root = win.contentView;
    id test = [objc_getClass(name) new];
    app.delegate = test;
    NSMenu *bar = [[NSMenu alloc] initWithTitle:@""], *menu = [[NSMenu alloc] initWithTitle:@"App"];
    NSMenuItem *top = [[NSMenuItem alloc] initWithTitle:@"App" action:0 keyEquivalent:@""];
    [menu addItemWithTitle:@"About" action:@selector(about:) keyEquivalent:@"i"];
    [menu addItemWithTitle:@"Copy" action:@selector(copy:) keyEquivalent:@"c"];
    [menu addItemWithTitle:@"Paste" action:@selector(paste:) keyEquivalent:@"v"];
    top.submenu = menu;
    [bar addItem:top];
    app.mainMenu = bar;
    [test start];
    [win makeKeyAndOrderFront:nil];
    [app run];
    return 0;
}

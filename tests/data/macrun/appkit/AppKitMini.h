/* The slice of Apple's Foundation/AppKit headers the test apps use, written out so the apps can be
 * compiled for macOS without Apple's SDK. Declarations match the SDK's (same names, types, ABI). */
#pragma once
typedef signed char BOOL;
#define YES ((BOOL)1)
#define NO ((BOOL)0)
#define nil ((id)0)
typedef long NSInteger;
typedef unsigned long NSUInteger;
typedef double CGFloat;
typedef struct objc_selector *SEL;
typedef struct objc_object *id;
typedef struct { CGFloat x, y; } NSPoint;
typedef struct { CGFloat width, height; } NSSize;
typedef struct { NSPoint origin; NSSize size; } NSRect;
static inline NSRect NSMakeRect(CGFloat x, CGFloat y, CGFloat w, CGFloat h) { NSRect r = {{x, y}, {w, h}}; return r; }
static inline NSPoint NSMakePoint(CGFloat x, CGFloat y) { NSPoint p = {x, y}; return p; }

@class NSString, NSNotification, NSMenu, NSMenuItem, NSEvent, NSDictionary, NSText, NSView, NSWindow;

__attribute__((objc_root_class))
@interface NSObject {
    Class isa;
}
+ (instancetype)alloc;
+ (instancetype)new;
- (instancetype)init;
- (id)self;
- (BOOL)respondsToSelector:(SEL)s;
- (BOOL)isKindOfClass:(Class)c;
- (NSString *)description;
@end
@protocol NSObject @end

@interface NSString : NSObject
+ (instancetype)stringWithFormat:(NSString *)format, ...;
+ (instancetype)stringWithUTF8String:(const char *)s;
- (const char *)UTF8String;
- (NSUInteger)length;
- (NSString *)stringByAppendingString:(NSString *)s;
- (BOOL)isEqualToString:(NSString *)s;
@end
@interface NSNotification : NSObject @end
@interface NSArray : NSObject
- (NSUInteger)count;
- (id)objectAtIndex:(NSUInteger)i;
@end
@interface NSMutableArray : NSArray
+ (instancetype)array;
- (void)addObject:(id)o;
@end
@interface NSTimer : NSObject
+ (NSTimer *)scheduledTimerWithTimeInterval:(double)t target:(id)target selector:(SEL)s userInfo:(id)u repeats:(BOOL)r;
- (void)invalidate;
@end
@interface NSProcessInfo : NSObject
+ (NSProcessInfo *)processInfo;
@property (readonly) NSString *processName;
@end
void NSLog(NSString *format, ...);

@interface NSColor : NSObject
+ (NSColor *)colorWithCalibratedRed:(CGFloat)r green:(CGFloat)g blue:(CGFloat)b alpha:(CGFloat)a;
+ (NSColor *)systemOrangeColor;
+ (NSColor *)whiteColor;
+ (NSColor *)blackColor;
- (void)setFill;
- (void)setStroke;
- (void)set;
@end
@interface NSFont : NSObject
+ (NSFont *)systemFontOfSize:(CGFloat)s;
+ (NSFont *)boldSystemFontOfSize:(CGFloat)s;
@end
@interface NSBezierPath : NSObject
+ (NSBezierPath *)bezierPathWithOvalInRect:(NSRect)r;
+ (NSBezierPath *)bezierPathWithRect:(NSRect)r;
+ (NSBezierPath *)bezierPathWithRoundedRect:(NSRect)r xRadius:(CGFloat)x yRadius:(CGFloat)y;
- (void)fill;
- (void)stroke;
@property CGFloat lineWidth;
@end
void NSRectFill(NSRect r);

@protocol NSApplicationDelegate <NSObject> @end

#define NSApplicationActivationPolicyRegular 0
@interface NSResponder : NSObject @end
@interface NSApplication : NSResponder
+ (NSApplication *)sharedApplication;
@property (weak) id<NSApplicationDelegate> delegate;
@property (strong) NSMenu *mainMenu;
- (BOOL)setActivationPolicy:(NSInteger)p;
- (void)activateIgnoringOtherApps:(BOOL)f;
- (void)run;
- (void)terminate:(id)sender;
@end
extern NSApplication *NSApp;

@interface NSView : NSResponder
- (instancetype)initWithFrame:(NSRect)frame;
@property NSRect frame;
@property (readonly) NSRect bounds;
- (void)addSubview:(NSView *)v;
- (void)setNeedsDisplay:(BOOL)f;
- (void)drawRect:(NSRect)dirty;
@end
@interface NSControl : NSView
@property (copy) NSString *stringValue;
@property (strong) NSFont *font;
@property (weak) id target;
@property SEL action;
@end
@interface NSTextField : NSControl
+ (instancetype)labelWithString:(NSString *)s;
+ (instancetype)textFieldWithString:(NSString *)s;
@end
@interface NSButton : NSControl
+ (instancetype)buttonWithTitle:(NSString *)title target:(id)target action:(SEL)action;
@property (copy) NSString *title;
@end
#define NSWindowStyleMaskTitled (1 << 0)
#define NSWindowStyleMaskClosable (1 << 1)
#define NSWindowStyleMaskMiniaturizable (1 << 2)
#define NSWindowStyleMaskResizable (1 << 3)
#define NSBackingStoreBuffered 2
@interface NSWindow : NSResponder
- (instancetype)initWithContentRect:(NSRect)r styleMask:(NSUInteger)style backing:(NSUInteger)b defer:(BOOL)d;
@property (copy) NSString *title;
@property (strong) NSView *contentView;
- (void)makeKeyAndOrderFront:(id)sender;
- (void)center;
@end
@interface NSMenu : NSObject
- (instancetype)initWithTitle:(NSString *)t;
- (void)addItem:(id)item;
@end
@interface NSMenuItem : NSObject
- (instancetype)initWithTitle:(NSString *)t action:(SEL)a keyEquivalent:(NSString *)k;
@property (strong) NSMenu *submenu;
@end

/* ---- used by Tally (storyboards, view controllers, Auto Layout) ---- */
int NSApplicationMain(int argc, const char **argv);
@interface NSDictionary : NSObject
+ (instancetype)dictionaryWithObjects:(const id *)objects forKeys:(const id *)keys count:(NSUInteger)n;
@end
@interface NSArray (Literals)
+ (instancetype)arrayWithObjects:(const id *)objects count:(NSUInteger)n;
@end
@class NSLayoutConstraint;
@interface NSLayoutAnchor : NSObject
- (NSLayoutConstraint *)constraintEqualToAnchor:(NSLayoutAnchor *)anchor;
- (NSLayoutConstraint *)constraintEqualToAnchor:(NSLayoutAnchor *)anchor constant:(CGFloat)c;
- (NSLayoutConstraint *)constraintLessThanOrEqualToAnchor:(NSLayoutAnchor *)anchor constant:(CGFloat)c;
- (NSLayoutConstraint *)constraintGreaterThanOrEqualToAnchor:(NSLayoutAnchor *)anchor constant:(CGFloat)c;
@end
@interface NSLayoutXAxisAnchor : NSLayoutAnchor @end
@interface NSLayoutYAxisAnchor : NSLayoutAnchor @end
@interface NSLayoutDimension : NSLayoutAnchor
- (NSLayoutConstraint *)constraintEqualToConstant:(CGFloat)c;
- (NSLayoutConstraint *)constraintGreaterThanOrEqualToConstant:(CGFloat)c;
@end
@interface NSLayoutConstraint : NSObject
+ (void)activateConstraints:(NSArray *)constraints;
+ (NSArray *)constraintsWithVisualFormat:(NSString *)format options:(NSUInteger)opts metrics:(NSDictionary *)metrics
                                   views:(NSDictionary *)views;
@property (getter=isActive) BOOL active;
@property CGFloat constant;
@end
@interface NSView (AutoLayout)
@property BOOL translatesAutoresizingMaskIntoConstraints;
@property (readonly) NSLayoutXAxisAnchor *leadingAnchor;
@property (readonly) NSLayoutXAxisAnchor *trailingAnchor;
@property (readonly) NSLayoutXAxisAnchor *centerXAnchor;
@property (readonly) NSLayoutYAxisAnchor *topAnchor;
@property (readonly) NSLayoutYAxisAnchor *bottomAnchor;
@property (readonly) NSLayoutDimension *widthAnchor;
@property (readonly) NSLayoutDimension *heightAnchor;
@end
#define NSUserInterfaceLayoutOrientationVertical 1
#define NSLayoutAttributeLeading 5
@interface NSStackView : NSView
+ (instancetype)stackViewWithViews:(NSArray *)views;
- (void)addArrangedSubview:(NSView *)view;
- (void)insertArrangedSubview:(NSView *)view atIndex:(NSInteger)index;
@property NSInteger orientation;
@property NSInteger alignment;
@property CGFloat spacing;
@property (readonly) NSArray *arrangedSubviews;
@end
@interface NSPopUpButton : NSButton
@property (readonly) NSInteger indexOfSelectedItem;
@property (readonly) NSString *titleOfSelectedItem;
@end
@interface NSViewController : NSResponder
@property (strong) NSView *view;
@property (copy) NSString *title;
- (void)viewDidLoad;
@end
@interface NSWindowController : NSResponder
@property (strong) NSWindow *window;
@end

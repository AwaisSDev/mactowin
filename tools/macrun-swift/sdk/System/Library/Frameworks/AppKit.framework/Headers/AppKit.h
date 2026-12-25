/* The part of Apple's AppKit headers that mactowin implements (mactowin's Swift SDK). Names, types
 * and ABI match Apple's; Swift names follow Apple's API notes. */
#pragma once
#include <Foundation/Foundation.h>
#include <CoreGraphics/CoreGraphics.h>
#include <CoreText/CoreText.h>
#include <QuartzCore/QuartzCore.h>

NS_ASSUME_NONNULL_BEGIN

@class NSApplication, NSWindow, NSView, NSMenu, NSMenuItem, NSEvent, NSColor, NSFont, NSGraphicsContext;

@interface NSResponder : NSObject <NSCoding>
- (instancetype)init NS_DESIGNATED_INITIALIZER;
- (nullable instancetype)initWithCoder:(NSCoder *)coder NS_DESIGNATED_INITIALIZER;
@property (nullable, weak) NSResponder *nextResponder;
- (void)doCommandBySelector:(SEL)selector NS_SWIFT_NAME(doCommand(by:));
@end

/* ---- the application ---- */
typedef NS_ENUM(NSInteger, NSApplicationActivationPolicy) {
    NSApplicationActivationPolicyRegular, NSApplicationActivationPolicyAccessory, NSApplicationActivationPolicyProhibited
};
typedef NS_ENUM(NSUInteger, NSApplicationTerminateReply) { NSTerminateCancel = 0, NSTerminateNow = 1, NSTerminateLater = 2 };

@protocol NSApplicationDelegate <NSObject>
@optional
- (void)applicationWillFinishLaunching:(NSNotification *)notification;
- (void)applicationDidFinishLaunching:(NSNotification *)notification;
- (void)applicationWillTerminate:(NSNotification *)notification;
- (BOOL)applicationShouldTerminateAfterLastWindowClosed:(NSApplication *)sender NS_SWIFT_NAME(applicationShouldTerminateAfterLastWindowClosed(_:));
- (NSApplicationTerminateReply)applicationShouldTerminate:(NSApplication *)sender;
@end

@interface NSApplication : NSResponder
@property (class, readonly, strong) __kindof NSApplication *sharedApplication NS_SWIFT_NAME(shared);
@property (nullable, weak) id<NSApplicationDelegate> delegate;
@property (nullable, strong) NSMenu *mainMenu;
@property (nullable, readonly, weak) NSWindow *keyWindow;
@property (readonly, copy) NSArray<NSWindow *> *windows;
- (BOOL)setActivationPolicy:(NSApplicationActivationPolicy)activationPolicy;
- (void)activateIgnoringOtherApps:(BOOL)flag;
- (void)run;
- (void)stop:(nullable id)sender;
- (void)terminate:(nullable id)sender;
- (BOOL)sendAction:(SEL)action to:(nullable id)target from:(nullable id)sender;
@end
extern __kindof NSApplication * _Null_unspecified NSApp;
int NSApplicationMain(int argc, const char *_Nonnull argv[_Nonnull]);

/* ---- views ---- */
typedef NS_OPTIONS(NSUInteger, NSAutoresizingMaskOptions) {
    NSViewNotSizable = 0, NSViewMinXMargin = 1, NSViewWidthSizable = 2, NSViewMaxXMargin = 4,
    NSViewMinYMargin = 8, NSViewHeightSizable = 16, NSViewMaxYMargin = 32
} NS_SWIFT_NAME(NSView.AutoresizingMask);

@class NSLayoutXAxisAnchor, NSLayoutYAxisAnchor, NSLayoutDimension;

@interface NSView : NSResponder
- (instancetype)initWithFrame:(NSRect)frameRect NS_DESIGNATED_INITIALIZER;
- (nullable instancetype)initWithCoder:(NSCoder *)coder NS_DESIGNATED_INITIALIZER;
- (instancetype)init;
@property NSRect frame;
@property NSRect bounds;
@property (nullable, readonly, unsafe_unretained) NSView *superview;
@property (copy) NSArray<__kindof NSView *> *subviews;
@property (nullable, readonly, unsafe_unretained) NSWindow *window;
@property (getter=isHidden) BOOL hidden;
@property (readonly, getter=isFlipped) BOOL flipped;
@property BOOL needsDisplay;
@property NSAutoresizingMaskOptions autoresizingMask;
@property BOOL translatesAutoresizingMaskIntoConstraints;
- (void)addSubview:(NSView *)view;
@property (nullable, strong) id compositingFilter;       /* (Core Image's filters) */
@property (copy) NSArray *contentFilters;
@property (copy) NSArray *backgroundFilters;
- (void)removeFromSuperview;
- (void)setNeedsDisplayInRect:(NSRect)invalidRect;
- (void)drawRect:(NSRect)dirtyRect NS_SWIFT_NAME(draw(_:));
- (void)display;
@property (readonly, strong) NSLayoutXAxisAnchor *leadingAnchor;
@property (readonly, strong) NSLayoutXAxisAnchor *trailingAnchor;
@property (readonly, strong) NSLayoutXAxisAnchor *centerXAnchor;
@property (readonly, strong) NSLayoutYAxisAnchor *topAnchor;
@property (readonly, strong) NSLayoutYAxisAnchor *bottomAnchor;
@property (readonly, strong) NSLayoutYAxisAnchor *centerYAnchor;
@property (readonly, strong) NSLayoutDimension *widthAnchor;
@property (readonly, strong) NSLayoutDimension *heightAnchor;
@end

/* ---- Auto Layout ---- */
@interface NSLayoutConstraint : NSObject
+ (void)activateConstraints:(NSArray<NSLayoutConstraint *> *)constraints;
+ (void)deactivateConstraints:(NSArray<NSLayoutConstraint *> *)constraints;
@property (getter=isActive) BOOL active;
@property CGFloat constant;
@end
@interface NSLayoutAnchor<AnchorType> : NSObject
- (NSLayoutConstraint *)constraintEqualToAnchor:(NSLayoutAnchor<AnchorType> *)anchor NS_SWIFT_NAME(constraint(equalTo:));
- (NSLayoutConstraint *)constraintEqualToAnchor:(NSLayoutAnchor<AnchorType> *)anchor constant:(CGFloat)c NS_SWIFT_NAME(constraint(equalTo:constant:));
- (NSLayoutConstraint *)constraintGreaterThanOrEqualToAnchor:(NSLayoutAnchor<AnchorType> *)anchor constant:(CGFloat)c NS_SWIFT_NAME(constraint(greaterThanOrEqualTo:constant:));
- (NSLayoutConstraint *)constraintLessThanOrEqualToAnchor:(NSLayoutAnchor<AnchorType> *)anchor constant:(CGFloat)c NS_SWIFT_NAME(constraint(lessThanOrEqualTo:constant:));
@end
@interface NSLayoutXAxisAnchor : NSLayoutAnchor<NSLayoutXAxisAnchor *> @end
@interface NSLayoutYAxisAnchor : NSLayoutAnchor<NSLayoutYAxisAnchor *> @end
@interface NSLayoutDimension : NSLayoutAnchor<NSLayoutDimension *>
- (NSLayoutConstraint *)constraintEqualToConstant:(CGFloat)c NS_SWIFT_NAME(constraint(equalToConstant:));
@end

typedef NS_ENUM(NSInteger, NSUserInterfaceLayoutOrientation) {
    NSUserInterfaceLayoutOrientationHorizontal = 0, NSUserInterfaceLayoutOrientationVertical = 1
};
@interface NSStackView : NSView
+ (instancetype)stackViewWithViews:(NSArray<NSView *> *)views NS_SWIFT_NAME(init(views:));
- (void)addArrangedSubview:(NSView *)view;
@property NSUserInterfaceLayoutOrientation orientation;
@property CGFloat spacing;
@property (readonly, copy) NSArray<__kindof NSView *> *arrangedSubviews;
@end

/* ---- controls ---- */
typedef NSInteger NSControlStateValue NS_TYPED_EXTENSIBLE_ENUM NS_SWIFT_NAME(NSControl.StateValue);
static const NSControlStateValue NSControlStateValueMixed = -1, NSControlStateValueOff = 0, NSControlStateValueOn = 1;
@interface NSControl : NSView
@property (nullable, weak) id target;
@property (nullable) SEL action;
@property (copy) NSString *stringValue;
@property int intValue;
@property NSInteger integerValue;
@property double doubleValue;
@property (nullable, strong) NSFont *font;
@property (getter=isEnabled) BOOL enabled;
@end

@interface NSTextField : NSControl
+ (instancetype)labelWithString:(NSString *)stringValue NS_SWIFT_NAME(init(labelWithString:));
+ (instancetype)textFieldWithString:(NSString *)stringValue NS_SWIFT_NAME(init(string:));
@property (nullable, copy) NSColor *textColor;
@property (getter=isEditable) BOOL editable;
@property (nullable, copy) NSString *placeholderString;
@end

@interface NSButton : NSControl
+ (instancetype)buttonWithTitle:(NSString *)title target:(nullable id)target action:(nullable SEL)action NS_SWIFT_NAME(init(title:target:action:));
+ (instancetype)checkboxWithTitle:(NSString *)title target:(nullable id)target action:(nullable SEL)action NS_SWIFT_NAME(init(checkboxWithTitle:target:action:));
@property (copy) NSString *title;
@property NSControlStateValue state;
@end

/* ---- windows ---- */
typedef NSInteger NSWindowLevel NS_TYPED_EXTENSIBLE_ENUM NS_SWIFT_NAME(NSWindow.Level);
static const NSWindowLevel NSNormalWindowLevel = 0, NSFloatingWindowLevel = 3, NSSubmenuWindowLevel = 3, NSTornOffMenuWindowLevel = 3,
    NSModalPanelWindowLevel = 8, NSMainMenuWindowLevel = 24, NSStatusWindowLevel = 25, NSPopUpMenuWindowLevel = 101, NSScreenSaverWindowLevel = 1000;
typedef NS_OPTIONS(NSUInteger, NSWindowStyleMask) {
    NSWindowStyleMaskBorderless = 0, NSWindowStyleMaskTitled = 1 << 0, NSWindowStyleMaskClosable = 1 << 1,
    NSWindowStyleMaskMiniaturizable = 1 << 2, NSWindowStyleMaskResizable = 1 << 3
} NS_SWIFT_NAME(NSWindow.StyleMask);
typedef NS_ENUM(NSUInteger, NSBackingStoreType) {
    NSBackingStoreRetained = 0, NSBackingStoreNonretained = 1, NSBackingStoreBuffered = 2
} NS_SWIFT_NAME(NSWindow.BackingStoreType);

@interface NSWindow : NSResponder
- (instancetype)initWithContentRect:(NSRect)contentRect styleMask:(NSWindowStyleMask)style backing:(NSBackingStoreType)backingStoreType defer:(BOOL)flag NS_DESIGNATED_INITIALIZER;
@property (copy) NSString *title;
@property (nullable, strong) __kindof NSView *contentView;
@property (nullable, weak) id delegate;
@property (readonly) NSRect frame;
@property (getter=isVisible, readonly) BOOL visible;
- (void)makeKeyAndOrderFront:(nullable id)sender;
- (void)orderOut:(nullable id)sender;
- (void)center;
- (void)close;
@end

/* ---- drawing ---- */
@interface NSColor : NSObject <NSCopying, NSSecureCoding>
+ (NSColor *)colorWithRed:(CGFloat)red green:(CGFloat)green blue:(CGFloat)blue alpha:(CGFloat)alpha NS_SWIFT_NAME(init(red:green:blue:alpha:));
+ (NSColor *)colorWithCalibratedRed:(CGFloat)red green:(CGFloat)green blue:(CGFloat)blue alpha:(CGFloat)alpha NS_SWIFT_NAME(init(calibratedRed:green:blue:alpha:));
+ (NSColor *)colorWithWhite:(CGFloat)white alpha:(CGFloat)alpha NS_SWIFT_NAME(init(white:alpha:));
@property (class, strong, readonly) NSColor *blackColor NS_SWIFT_NAME(black);
@property (class, strong, readonly) NSColor *whiteColor NS_SWIFT_NAME(white);
@property (class, strong, readonly) NSColor *redColor NS_SWIFT_NAME(red);
@property (class, strong, readonly) NSColor *greenColor NS_SWIFT_NAME(green);
@property (class, strong, readonly) NSColor *blueColor NS_SWIFT_NAME(blue);
@property (class, strong, readonly) NSColor *systemOrangeColor NS_SWIFT_NAME(systemOrange);
@property (class, strong, readonly) NSColor *systemBlueColor NS_SWIFT_NAME(systemBlue);
@property (class, strong, readonly) NSColor *labelColor;
@property (class, strong, readonly) NSColor *secondaryLabelColor;
@property (readonly) CGColorRef CGColor NS_SWIFT_NAME(cgColor);
- (void)set;
- (void)setFill;
- (void)setStroke;
@end

@interface NSFont : NSObject <NSCopying, NSSecureCoding>
+ (NSFont *)systemFontOfSize:(CGFloat)fontSize;
+ (NSFont *)boldSystemFontOfSize:(CGFloat)fontSize;
+ (nullable NSFont *)fontWithName:(NSString *)fontName size:(CGFloat)fontSize;
@property (readonly) CGFloat pointSize;
@end

FOUNDATION_EXPORT NSAttributedStringKey const NSFontAttributeName NS_SWIFT_NAME(font);
FOUNDATION_EXPORT NSAttributedStringKey const NSForegroundColorAttributeName NS_SWIFT_NAME(foregroundColor);

@interface NSGraphicsContext : NSObject
@property (class, nullable, strong) NSGraphicsContext *currentContext NS_SWIFT_NAME(current);
@property (readonly) CGContextRef CGContext NS_SWIFT_NAME(cgContext);
@end

@interface NSBezierPath : NSObject <NSCopying, NSSecureCoding>
+ (NSBezierPath *)bezierPathWithRect:(NSRect)rect NS_SWIFT_NAME(init(rect:));
+ (NSBezierPath *)bezierPathWithOvalInRect:(NSRect)rect NS_SWIFT_NAME(init(ovalIn:));
+ (NSBezierPath *)bezierPathWithRoundedRect:(NSRect)rect xRadius:(CGFloat)xRadius yRadius:(CGFloat)yRadius NS_SWIFT_NAME(init(roundedRect:xRadius:yRadius:));
@property CGFloat lineWidth;
- (void)fill;
- (void)stroke;
@end
void NSRectFill(NSRect rect) NS_SWIFT_NAME(__NSRectFill(_:));

@interface NSString (NSStringDrawing)
- (void)drawAtPoint:(NSPoint)point withAttributes:(nullable NSDictionary<NSAttributedStringKey, id> *)attrs NS_SWIFT_NAME(draw(at:withAttributes:));
@end

/* ---- menus ---- */
@interface NSMenu : NSObject
- (instancetype)initWithTitle:(NSString *)title NS_DESIGNATED_INITIALIZER;
- (void)addItem:(NSMenuItem *)newItem;
- (NSMenuItem *)addItemWithTitle:(NSString *)string action:(nullable SEL)selector keyEquivalent:(NSString *)charCode;
@property (copy) NSString *title;
@end
@interface NSMenuItem : NSObject
- (instancetype)initWithTitle:(NSString *)string action:(nullable SEL)selector keyEquivalent:(NSString *)charCode NS_DESIGNATED_INITIALIZER;
@property (nullable, strong) NSMenu *submenu;
@property (nullable, weak) id target;
@property (copy) NSString *title;
+ (NSMenuItem *)separatorItem;
@end

/* ---- drawing, events and sounds the overlay adds to ---- */
typedef NS_ENUM(NSUInteger, NSCompositingOperation) {
    NSCompositingOperationClear, NSCompositingOperationCopy, NSCompositingOperationSourceOver, NSCompositingOperationSourceIn,
    NSCompositingOperationSourceOut, NSCompositingOperationSourceAtop, NSCompositingOperationDestinationOver,
    NSCompositingOperationDestinationIn, NSCompositingOperationDestinationOut, NSCompositingOperationDestinationAtop,
    NSCompositingOperationXOR, NSCompositingOperationPlusDarker, NSCompositingOperationPlusLighter = 13
};
typedef NS_ENUM(NSUInteger, NSAnimationEffect) { NSAnimationEffectDisappearingItemDefault = 0, NSAnimationEffectPoof = 10 };
void NSRectClip(NSRect rect) NS_REFINED_FOR_SWIFT;
void NSRectFillUsingOperation(NSRect rect, NSCompositingOperation op) NS_REFINED_FOR_SWIFT;
void NSFrameRectWithWidthUsingOperation(NSRect rect, CGFloat frameWidth, NSCompositingOperation op) NS_REFINED_FOR_SWIFT;
void NSBeep(void) NS_REFINED_FOR_SWIFT;
@interface NSSound : NSObject
@end
@interface NSCursor : NSObject
@end
@interface NSEvent : NSObject
@property (nullable, readonly, copy) NSString *charactersIgnoringModifiers;
@end

NS_ASSUME_NONNULL_END

#include "AppKitGenerated.h"

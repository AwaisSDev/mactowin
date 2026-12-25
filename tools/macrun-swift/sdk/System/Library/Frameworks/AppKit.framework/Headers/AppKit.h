/* The part of Apple's AppKit headers that maclayer implements (maclayer's Swift SDK). Names, types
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
- (void)application:(NSApplication *)application openURLs:(NSArray<NSURL *> *)urls NS_SWIFT_NAME(application(_:open:));
- (BOOL)application:(NSApplication *)sender openFile:(NSString *)filename NS_SWIFT_NAME(application(_:openFile:));
- (void)application:(NSApplication *)sender openFiles:(NSArray<NSString *> *)filenames NS_SWIFT_NAME(application(_:openFiles:));
- (BOOL)application:(NSApplication *)sender openTempFile:(NSString *)filename NS_SWIFT_NAME(application(_:openTempFile:));
- (BOOL)applicationShouldOpenUntitledFile:(NSApplication *)sender NS_SWIFT_NAME(applicationShouldOpenUntitledFile(_:));
- (BOOL)applicationOpenUntitledFile:(NSApplication *)sender NS_SWIFT_NAME(applicationOpenUntitledFile(_:));
- (BOOL)application:(id)sender openFileWithoutUI:(NSString *)filename NS_SWIFT_NAME(application(_:openFileWithoutUI:));
- (BOOL)application:(NSApplication *)sender printFile:(NSString *)filename NS_SWIFT_NAME(application(_:printFile:));
- (BOOL)applicationShouldHandleReopen:(NSApplication *)sender hasVisibleWindows:(BOOL)hasVisibleWindows NS_SWIFT_NAME(applicationShouldHandleReopen(_:hasVisibleWindows:));
- (nullable NSMenu *)applicationDockMenu:(NSApplication *)sender NS_SWIFT_NAME(applicationDockMenu(_:));
- (NSError *)application:(NSApplication *)application willPresentError:(NSError *)error NS_SWIFT_NAME(application(_:willPresentError:));
- (void)application:(NSApplication *)application didRegisterForRemoteNotificationsWithDeviceToken:(NSData *)deviceToken;
- (void)application:(NSApplication *)application didFailToRegisterForRemoteNotificationsWithError:(NSError *)error;
- (void)application:(NSApplication *)application didReceiveRemoteNotification:(NSDictionary<NSString *, id> *)userInfo;
- (BOOL)applicationSupportsSecureRestorableState:(NSApplication *)app NS_SWIFT_NAME(applicationSupportsSecureRestorableState(_:));
- (void)application:(NSApplication *)app willEncodeRestorableState:(NSCoder *)coder;
- (void)application:(NSApplication *)app didDecodeRestorableState:(NSCoder *)coder;
- (BOOL)application:(NSApplication *)application willContinueUserActivityWithType:(NSString *)userActivityType;
- (void)application:(NSApplication *)application didFailToContinueUserActivityWithType:(NSString *)userActivityType error:(NSError *)error;
- (BOOL)application:(NSApplication *)sender delegateHandlesKey:(NSString *)key;
- (void)applicationWillHide:(NSNotification *)notification;
- (void)applicationDidHide:(NSNotification *)notification;
- (void)applicationWillUnhide:(NSNotification *)notification;
- (void)applicationDidUnhide:(NSNotification *)notification;
- (void)applicationWillBecomeActive:(NSNotification *)notification;
- (void)applicationDidBecomeActive:(NSNotification *)notification;
- (void)applicationWillResignActive:(NSNotification *)notification;
- (void)applicationDidResignActive:(NSNotification *)notification;
- (void)applicationWillUpdate:(NSNotification *)notification;
- (void)applicationDidUpdate:(NSNotification *)notification;
- (void)applicationDidChangeScreenParameters:(NSNotification *)notification;
- (void)applicationDidChangeOcclusionState:(NSNotification *)notification;
- (void)applicationProtectedDataWillBecomeUnavailable:(NSNotification *)notification;
- (void)applicationProtectedDataDidBecomeAvailable:(NSNotification *)notification;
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
- (instancetype)initWithFrame:(NSRect)frameRect NS_DESIGNATED_INITIALIZER;
- (nullable instancetype)initWithCoder:(NSCoder *)coder NS_DESIGNATED_INITIALIZER;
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
static const NSWindowLevel NSNormalWindowLevel NS_SWIFT_NAME(NSWindowLevel.normal) = 0;
static const NSWindowLevel NSFloatingWindowLevel NS_SWIFT_NAME(NSWindowLevel.floating) = 3;
static const NSWindowLevel NSSubmenuWindowLevel NS_SWIFT_NAME(NSWindowLevel.submenu) = 3;
static const NSWindowLevel NSTornOffMenuWindowLevel NS_SWIFT_NAME(NSWindowLevel.tornOffMenu) = 3;
static const NSWindowLevel NSModalPanelWindowLevel NS_SWIFT_NAME(NSWindowLevel.modalPanel) = 8;
static const NSWindowLevel NSMainMenuWindowLevel NS_SWIFT_NAME(NSWindowLevel.mainMenu) = 24;
static const NSWindowLevel NSStatusWindowLevel NS_SWIFT_NAME(NSWindowLevel.statusBar) = 25;
static const NSWindowLevel NSPopUpMenuWindowLevel NS_SWIFT_NAME(NSWindowLevel.popUpMenu) = 101;
static const NSWindowLevel NSScreenSaverWindowLevel NS_SWIFT_NAME(NSWindowLevel.screenSaver) = 1000;
static const CGFloat NSVariableStatusItemLength NS_SWIFT_NAME(NSStatusItem.variableLength) = -1.0;
static const CGFloat NSSquareStatusItemLength NS_SWIFT_NAME(NSStatusItem.squareLength) = -2.0;
typedef NS_OPTIONS(NSUInteger, NSWindowStyleMask) {
    NSWindowStyleMaskBorderless = 0, NSWindowStyleMaskTitled = 1 << 0, NSWindowStyleMaskClosable = 1 << 1,
    NSWindowStyleMaskMiniaturizable = 1 << 2, NSWindowStyleMaskResizable = 1 << 3, NSWindowStyleMaskUtilityWindow = 1 << 4,
    NSWindowStyleMaskDocModalWindow = 1 << 6, NSWindowStyleMaskNonactivatingPanel = 1 << 7, NSWindowStyleMaskTexturedBackground = 1 << 8,
    NSWindowStyleMaskUnifiedTitleAndToolbar = 1 << 12, NSWindowStyleMaskHUDWindow = 1 << 13, NSWindowStyleMaskFullScreen = 1 << 14,
    NSWindowStyleMaskFullSizeContentView = 1 << 15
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
@property (readonly, getter=isSeparatorItem) BOOL separatorItem;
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

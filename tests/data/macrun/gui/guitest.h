/* What the GUI tests (guitest.m) use beyond AppKitMini.h. Declarations match Apple's headers. */
#pragma once
#include <stdio.h>
#include <string.h>
#include "../appkit/AppKitMini.h"
typedef struct { NSUInteger location, length; } NSRange;
static inline NSRange NSMakeRange(NSUInteger l, NSUInteger n) { NSRange r = {l, n}; return r; }
#define NSNotFound 0x7fffffffffffffffL
#define NSCommandKeyMask (1UL << 20)
#define NSShiftKeyMask (1UL << 17)

@interface NSNotification (More)
- (id)object;
- (NSString *)name;
- (NSDictionary *)userInfo;
@end
@interface NSNumber : NSObject
+ (NSNumber *)numberWithInteger:(NSInteger)n;
+ (NSNumber *)numberWithInt:(int)n;
+ (NSNumber *)numberWithDouble:(double)n;
+ (NSNumber *)numberWithBool:(BOOL)n;
- (NSInteger)integerValue;
@end
@interface NSDictionary (More)
- (id)objectForKey:(id)k;
- (id)objectForKeyedSubscript:(id)k;
@end
@interface NSArray (More)
- (id)objectAtIndexedSubscript:(NSUInteger)i;
- (id)lastObject;
@end
@interface NSMutableDictionary : NSDictionary
+ (instancetype)dictionary;
- (void)setObject:(id)o forKey:(id)k;
@end
@interface NSEvent : NSObject
@property (readonly) NSInteger clickCount;
@property (readonly) NSInteger type;
@property (readonly) NSUInteger modifierFlags;
@property (readonly) NSString *characters;
@property (readonly) unsigned short keyCode;
@property (readonly) NSPoint locationInWindow;
@end
@interface NSResponder (More)
- (void)mouseDown:(NSEvent *)e;
- (void)mouseDragged:(NSEvent *)e;
- (void)mouseUp:(NSEvent *)e;
- (void)scrollWheel:(NSEvent *)e;
- (void)keyDown:(NSEvent *)e;
- (BOOL)acceptsFirstResponder;
- (BOOL)becomeFirstResponder;
- (BOOL)resignFirstResponder;
- (id)nextResponder;
@end
@interface NSView (More)
- (NSPoint)convertPoint:(NSPoint)p fromView:(NSView *)v;
- (NSRect)convertRect:(NSRect)r toView:(NSView *)v;
- (NSRect)visibleRect;
- (NSView *)superview;
- (NSArray *)subviews;
- (NSWindow *)window;
- (BOOL)isFlipped;
@property NSInteger tag;
@property NSUInteger autoresizingMask;
@end
@interface NSWindow (More)
- (BOOL)makeFirstResponder:(NSResponder *)r;
- (NSResponder *)firstResponder;
- (NSText *)fieldEditor:(BOOL)create forObject:(id)o;
- (void)setDefaultButtonCell:(id)c;
@property (weak) id delegate;
@end
@interface NSControl (More)
@property NSInteger integerValue;
@property double doubleValue;
@property (strong) id objectValue;
@property (getter=isEnabled) BOOL enabled;
- (id)cell;
- (NSText *)currentEditor;
@end
@interface NSButton (More)
+ (instancetype)checkboxWithTitle:(NSString *)t target:(id)target action:(SEL)a;
@property (copy) NSString *keyEquivalent;
@property NSInteger state;
@end
@interface NSFont (More)
+ (NSFont *)fontWithName:(NSString *)n size:(CGFloat)s;
+ (NSFont *)userFixedPitchFontOfSize:(CGFloat)s;
@property (readonly) NSString *fontName, *familyName, *displayName;
@property (readonly) CGFloat pointSize;
@property (readonly, getter=isFixedPitch) BOOL fixedPitch;
@end
@interface NSFontManager : NSObject
+ (NSFontManager *)sharedFontManager;
- (void)setSelectedFont:(NSFont *)f isMultiple:(BOOL)m;
- (NSFont *)selectedFont;
- (NSFont *)convertFont:(NSFont *)f;
- (void)orderFrontFontPanel:(id)sender;
- (NSFont *)convertFont:(NSFont *)f toHaveTrait:(NSUInteger)t;
- (NSFont *)convertFont:(NSFont *)f toSize:(CGFloat)s;
- (NSUInteger)traitsOfFont:(NSFont *)f;
- (NSArray *)availableFontFamilies;
@end
@interface NSText : NSView
@property (copy) NSString *string;
@property NSRange selectedRange;
- (void)selectAll:(id)s;
@property (weak) id delegate;
@end
@interface NSTextField (More)
@property (weak) id delegate;
@property (getter=isEditable) BOOL editable;
@property (copy) NSString *placeholderString;
@end
@interface NSObject (More)
- (void)bind:(NSString *)b toObject:(id)o withKeyPath:(NSString *)k options:(NSDictionary *)opts;
- (void)setValue:(id)v forKey:(NSString *)k;
- (id)valueForKey:(NSString *)k;
- (BOOL)isEqual:(id)o;
+ (Class)class;
@end
@interface NSMenu (More)
- (NSMenuItem *)addItemWithTitle:(NSString *)t action:(SEL)a keyEquivalent:(NSString *)k;
@end


@interface NSNotificationCenter : NSObject
+ (NSNotificationCenter *)defaultCenter;
- (void)addObserver:(id)o selector:(SEL)s name:(NSString *)n object:(id)obj;
@end
@interface NSIndexSet : NSObject
+ (instancetype)indexSetWithIndex:(NSUInteger)i;
+ (instancetype)indexSetWithIndexesInRange:(NSRange)r;
- (NSUInteger)count;
- (NSUInteger)firstIndex;
- (NSUInteger)lastIndex;
@end
@interface NSMutableArray (More)
+ (instancetype)arrayWithArray:(NSArray *)a;
- (void)removeObjectAtIndex:(NSUInteger)i;
- (void)insertObject:(id)o atIndex:(NSUInteger)i;
- (void)sortUsingDescriptors:(NSArray *)d;
- (void)setObject:(id)o atIndexedSubscript:(NSUInteger)i;
@end
@interface NSSortDescriptor : NSObject
+ (instancetype)sortDescriptorWithKey:(NSString *)k ascending:(BOOL)a;
@property (readonly) NSString *key;
@property (readonly) BOOL ascending;
@end
@interface NSView (Scrolling)
- (BOOL)scrollRectToVisible:(NSRect)r;
- (void)scrollPoint:(NSPoint)p;
@property (copy) NSString *identifier;
@end
@interface NSScroller : NSControl
@property double knobProportion;
@end
@interface NSClipView : NSView
@property (strong) NSView *documentView;
@property BOOL postsBoundsChangedNotifications;
@end
@interface NSScrollView : NSView
@property (strong) NSView *documentView;
@property (strong) NSClipView *contentView;
@property BOOL hasVerticalScroller, hasHorizontalScroller, autohidesScrollers;
@property NSUInteger borderType;
@property (strong) NSScroller *verticalScroller, *horizontalScroller;
- (NSRect)documentVisibleRect;
- (NSSize)contentSize;
@end
@interface NSCell : NSObject
@property (copy) NSString *stringValue;
@property (strong) id objectValue;
@property (getter=isHighlighted) BOOL highlighted;
- (void)drawInteriorWithFrame:(NSRect)f inView:(NSView *)v;
@end
@interface NSTextFieldCell : NSCell @end
@interface NSButtonCell : NSCell
- (void)setButtonType:(NSUInteger)t;
@property (copy) NSString *title;
@end
@interface NSTableColumn : NSObject
- (instancetype)initWithIdentifier:(NSString *)i;
@property (copy) NSString *identifier, *title;
@property CGFloat width, minWidth, maxWidth;
@property (strong) NSSortDescriptor *sortDescriptorPrototype;
@property (strong) id dataCell;
@property (getter=isEditable) BOOL editable;
@end
@interface NSTableView : NSControl
@property (weak) id dataSource, delegate;
@property (strong) NSView *headerView;
@property CGFloat rowHeight;
@property BOOL allowsMultipleSelection, allowsEmptySelection, usesAlternatingRowBackgroundColors;
@property (copy) NSArray *sortDescriptors;
@property SEL doubleAction;
@property (readonly) NSInteger clickedRow, clickedColumn, selectedRow, numberOfRows;
@property (readonly) NSIndexSet *selectedRowIndexes;
- (void)addTableColumn:(NSTableColumn *)c;
- (void)reloadData;
- (NSView *)makeViewWithIdentifier:(NSString *)i owner:(id)o;
- (void)selectRowIndexes:(NSIndexSet *)i byExtendingSelection:(BOOL)e;
- (void)scrollRowToVisible:(NSInteger)r;
- (NSInteger)rowForView:(NSView *)v;
- (void)insertRowsAtIndexes:(NSIndexSet *)i withAnimation:(NSUInteger)o;
- (void)removeRowsAtIndexes:(NSIndexSet *)i withAnimation:(NSUInteger)o;
- (NSRect)rectOfRow:(NSInteger)r;
- (NSRange)rowsInRect:(NSRect)r;
@end
@interface NSOutlineView : NSTableView
@property (strong) NSTableColumn *outlineTableColumn;
- (void)expandItem:(id)i;
- (void)collapseItem:(id)i;
- (BOOL)isItemExpanded:(id)i;
- (id)itemAtRow:(NSInteger)r;
- (NSInteger)rowForItem:(id)i;
- (NSInteger)levelForRow:(NSInteger)r;
- (id)parentForItem:(id)i;
@end
@interface NSTableCellView : NSView
@property (strong) NSTextField *textField;
@property (strong) id objectValue;
@end
@interface NSTextField (Label)
+ (instancetype)labelWithString:(NSString *)s;
@end

static inline void say(NSString *format, ...) __attribute__((format(__NSString__, 1, 2)));
@interface NSString (Args)
- (instancetype)initWithFormat:(NSString *)f arguments:(__builtin_va_list)a;
@end
static inline void say(NSString *format, ...) {
    __builtin_va_list a;
    __builtin_va_start(a, format);
    printf("%s\n", [[[NSString alloc] initWithFormat:format arguments:a] UTF8String]);
    __builtin_va_end(a);
    fflush(stdout);
}

/* ---- text */
@class NSData, NSTextStorage, NSLayoutManager, NSTextContainer, NSUndoManager, NSAttributedString;
@interface NSObject (TextCopying)
- (id)copy;
- (id)mutableCopy;
@end
@interface NSString (Text)
- (BOOL)isEqualToString:(NSString *)s;
- (NSData *)dataUsingEncoding:(NSUInteger)e;
- (NSUInteger)length;
@end
@interface NSDictionary (Literal)
+ (instancetype)dictionaryWithObjects:(const id[])o forKeys:(const id[])k count:(NSUInteger)n;
@end
@interface NSUndoManager : NSObject
- (void)undo;
- (void)redo;
@property (readonly) BOOL canUndo;
@end
@interface NSParagraphStyle : NSObject
+ (NSParagraphStyle *)defaultParagraphStyle;
@end
@interface NSMutableParagraphStyle : NSParagraphStyle
@property NSInteger alignment;
@property CGFloat headIndent;
@property CGFloat firstLineHeadIndent;
@property CGFloat paragraphSpacing;
@end
@interface NSAttributedString : NSObject
- (instancetype)initWithString:(NSString *)s attributes:(NSDictionary *)a;
- (instancetype)initWithRTF:(NSData *)d documentAttributes:(NSDictionary **)a;
- (instancetype)initWithHTML:(NSData *)d documentAttributes:(NSDictionary **)a;
- (NSData *)RTFFromRange:(NSRange)r documentAttributes:(NSDictionary *)a;
- (NSString *)string;
- (NSUInteger)length;
- (NSSize)size;
- (NSRect)boundingRectWithSize:(NSSize)s options:(NSUInteger)o;
- (void)drawInRect:(NSRect)r;
- (id)attribute:(NSString *)n atIndex:(NSUInteger)i effectiveRange:(NSRange *)r;
@end
@interface NSMutableAttributedString : NSAttributedString
- (void)addAttribute:(NSString *)n value:(id)v range:(NSRange)r;
- (void)appendAttributedString:(NSAttributedString *)s;
- (void)replaceCharactersInRange:(NSRange)r withString:(NSString *)s;
- (void)beginEditing;
- (void)endEditing;
@end
@interface NSTextStorage : NSMutableAttributedString
@property (weak) id delegate;
@property (readonly) NSRange editedRange;
@end
@interface NSLayoutManager : NSObject
- (NSRange)glyphRangeForTextContainer:(NSTextContainer *)c;
- (NSRect)usedRectForTextContainer:(NSTextContainer *)c;
- (NSRect)boundingRectForGlyphRange:(NSRange)r inTextContainer:(NSTextContainer *)c;
- (NSUInteger)characterIndexForPoint:(NSPoint)p inTextContainer:(NSTextContainer *)c
    fractionOfDistanceBetweenInsertionPoints:(CGFloat *)f;
- (void)addTemporaryAttribute:(NSString *)n value:(id)v forCharacterRange:(NSRange)r;
- (void)enumerateLineFragmentsForGlyphRange:(NSRange)r
    usingBlock:(void (^)(NSRect rect, NSRect used, NSTextContainer *c, NSRange range, BOOL *stop))b;
@end
@interface NSTextContainer : NSObject
@property CGFloat lineFragmentPadding;
@property BOOL widthTracksTextView;
@property NSSize containerSize;
@end
@interface NSTextView : NSText
- (NSTextStorage *)textStorage;
- (NSLayoutManager *)layoutManager;
- (NSTextContainer *)textContainer;
@property (weak) id delegate;
@property BOOL allowsUndo;
@property (getter=isRichText) BOOL richText;
@property (getter=isVerticallyResizable) BOOL verticallyResizable;
@property (getter=isHorizontallyResizable) BOOL horizontallyResizable;
@property (getter=isEditable) BOOL editable;
@property NSSize textContainerInset;
@property NSSize maxSize;
@property (copy) NSDictionary *typingAttributes;
- (void)setFont:(NSFont *)f;
- (NSUndoManager *)undoManager;
- (void)insertText:(id)s replacementRange:(NSRange)r;
@end
extern NSString *const NSFontAttributeName, *const NSForegroundColorAttributeName, *const NSParagraphStyleAttributeName,
    *const NSBackgroundColorAttributeName, *const NSUnderlineStyleAttributeName, *const NSLinkAttributeName;

// ---------------------------------------------------------------- drawing
static inline NSSize NSMakeSize(CGFloat w, CGFloat h) { NSSize s = {w, h}; return s; }
typedef struct CGContext *CGContextRef;
typedef const struct CGColor *CGColorRef;
typedef const struct CGPath *CGPathRef;
typedef const struct CGFont *CGFontRef;
typedef struct CGColorSpace *CGColorSpaceRef;
typedef struct CGGradient *CGGradientRef;
typedef struct CGFunction *CGFunctionRef;
typedef struct CGShading *CGShadingRef;
typedef struct CGImage *CGImageRef;
typedef const struct __CTLine *CTLineRef;
typedef const struct __CTRun *CTRunRef;
typedef const struct __CTTypesetter *CTTypesetterRef;
typedef const struct __CTFramesetter *CTFramesetterRef;
typedef const struct __CTFrame *CTFrameRef;
typedef struct { CGFloat a, b, c, d, tx, ty; } CGAffineTransform;
typedef struct { long location, length; } CFRange;
typedef struct { unsigned version; void (*evaluate)(void *, const CGFloat *, CGFloat *); void (*release)(void *); }
    CGFunctionCallbacks;
@interface NSBezierPath (More)
+ (NSBezierPath *)bezierPath;
+ (void)fillRect:(NSRect)r;
+ (void)strokeLineFromPoint:(NSPoint)a toPoint:(NSPoint)b;
@property CGFloat lineWidth;
@property NSUInteger lineCapStyle, lineJoinStyle, windingRule;
@property (readonly) NSRect bounds, controlPointBounds;
@property (readonly) NSPoint currentPoint;
@property (readonly) NSInteger elementCount;
@property (readonly) BOOL isEmpty;
@property (readonly) NSBezierPath *bezierPathByReversingPath;
- (void)moveToPoint:(NSPoint)p;
- (void)lineToPoint:(NSPoint)p;
- (void)relativeLineToPoint:(NSPoint)p;
- (void)curveToPoint:(NSPoint)p controlPoint1:(NSPoint)a controlPoint2:(NSPoint)b;
- (void)relativeCurveToPoint:(NSPoint)p controlPoint1:(NSPoint)a controlPoint2:(NSPoint)b;
- (void)appendBezierPathWithRect:(NSRect)r;
- (void)appendBezierPathWithArcWithCenter:(NSPoint)c radius:(CGFloat)r startAngle:(CGFloat)a endAngle:(CGFloat)b;
- (void)closePath;
- (void)setLineDash:(const CGFloat *)d count:(NSInteger)n phase:(CGFloat)p;
- (NSUInteger)elementAtIndex:(NSInteger)i associatedPoints:(NSPoint *)p;
- (BOOL)containsPoint:(NSPoint)p;
- (void)fill;
- (void)stroke;
- (void)addClip;
@end
@interface NSAffineTransform : NSObject
+ (NSAffineTransform *)transform;
- (void)translateXBy:(CGFloat)x yBy:(CGFloat)y;
- (void)rotateByDegrees:(CGFloat)a;
- (void)concat;
@end
@interface NSShadow : NSObject
@property NSSize shadowOffset;
@property CGFloat shadowBlurRadius;
@property (strong) NSColor *shadowColor;
- (void)set;
@end
@interface NSGradient : NSObject
- (id)initWithStartingColor:(NSColor *)a endingColor:(NSColor *)b;
- (id)initWithColorsAndLocations:(NSColor *)c, ...;
- (void)drawInRect:(NSRect)r angle:(CGFloat)a;
- (void)drawInBezierPath:(NSBezierPath *)p relativeCenterPosition:(NSPoint)c;
- (NSColor *)interpolatedColorAtLocation:(CGFloat)t;
@end
@interface NSGraphicsContext : NSObject
+ (NSGraphicsContext *)currentContext;
+ (void)setCurrentContext:(NSGraphicsContext *)c;
+ (NSGraphicsContext *)graphicsContextWithCGContext:(CGContextRef)c flipped:(BOOL)f;
+ (void)saveGraphicsState;
+ (void)restoreGraphicsState;
@property (readonly) CGContextRef CGContext;
@property (readonly) BOOL isFlipped;
@end
@interface NSImage : NSObject
+ (NSImage *)imageWithSize:(NSSize)s flipped:(BOOL)f drawingHandler:(BOOL (^)(NSRect))h;
- (id)initWithSize:(NSSize)s;
- (void)lockFocus;
- (void)unlockFocus;
- (void)drawInRect:(NSRect)r;
- (void)drawInRect:(NSRect)r fromRect:(NSRect)f operation:(NSUInteger)o fraction:(CGFloat)a;
@end
@interface NSColor (Drawing)
+ (NSColor *)colorWithCalibratedRed:(CGFloat)r green:(CGFloat)g blue:(CGFloat)b alpha:(CGFloat)a;
@property (readonly) CGFloat redComponent, greenComponent, blueComponent;
@property (readonly) CGColorRef CGColor;
- (void)set;
- (void)setFill;
- (void)setStroke;
@end
@interface NSString (Drawing)
- (void)drawAtPoint:(NSPoint)p withAttributes:(NSDictionary *)a;
@end
void NSRectFill(NSRect r);
void NSFrameRectWithWidth(NSRect r, CGFloat w);
CGColorSpaceRef CGColorSpaceCreateDeviceRGB(void);
CGContextRef CGBitmapContextCreate(void *d, size_t w, size_t h, size_t bpc, size_t row, CGColorSpaceRef s, unsigned info);
CGImageRef CGBitmapContextCreateImage(CGContextRef c);
void CGContextSaveGState(CGContextRef c);
void CGContextRestoreGState(CGContextRef c);
void CGContextTranslateCTM(CGContextRef c, CGFloat x, CGFloat y);
void CGContextScaleCTM(CGContextRef c, CGFloat x, CGFloat y);
void CGContextRotateCTM(CGContextRef c, CGFloat a);
CGAffineTransform CGContextGetCTM(CGContextRef c);
NSRect CGContextGetClipBoundingBox(CGContextRef c);
void CGContextSetRGBFillColor(CGContextRef c, CGFloat r, CGFloat g, CGFloat b, CGFloat a);
void CGContextFillRect(CGContextRef c, NSRect r);
void CGContextFillEllipseInRect(CGContextRef c, NSRect r);
void CGContextClipToRect(CGContextRef c, NSRect r);
void CGContextClipToMask(CGContextRef c, NSRect r, CGImageRef m);
void CGContextDrawImage(CGContextRef c, NSRect r, CGImageRef i);
void CGContextAddEllipseInRect(CGContextRef c, NSRect r);
void CGContextAddRect(CGContextRef c, NSRect r);
void CGContextEOFillPath(CGContextRef c);
void CGContextClip(CGContextRef c);
void CGContextSetTextPosition(CGContextRef c, CGFloat x, CGFloat y);
CGGradientRef CGGradientCreateWithColorComponents(CGColorSpaceRef s, const CGFloat *c, const CGFloat *l, size_t n);
void CGContextDrawLinearGradient(CGContextRef c, CGGradientRef g, NSPoint a, NSPoint b, unsigned o);
void CGContextDrawRadialGradient(CGContextRef c, CGGradientRef g, NSPoint a, CGFloat r, NSPoint b, CGFloat s, unsigned o);
CGFunctionRef CGFunctionCreate(void *i, size_t n, const CGFloat *d, size_t m, const CGFloat *r, const CGFunctionCallbacks *c);
CGShadingRef CGShadingCreateAxial(CGColorSpaceRef s, NSPoint a, NSPoint b, CGFunctionRef f, BOOL x, BOOL y);
void CGContextDrawShading(CGContextRef c, CGShadingRef s);
CGPathRef CGPathCreateWithRect(NSRect r, const CGAffineTransform *m);
CTLineRef CTLineCreateWithAttributedString(NSAttributedString *a);
void CTLineDraw(CTLineRef l, CGContextRef c);
double CTLineGetTypographicBounds(CTLineRef l, CGFloat *a, CGFloat *d, CGFloat *g);
CGFloat CTLineGetOffsetForStringIndex(CTLineRef l, long i, CGFloat *s);
long CTLineGetStringIndexForPosition(CTLineRef l, NSPoint p);
NSArray *CTLineGetGlyphRuns(CTLineRef l);
CFRange CTLineGetStringRange(CTLineRef l);
long CTRunGetGlyphCount(CTRunRef r);
CFRange CTRunGetStringRange(CTRunRef r);
void CTRunGetStringIndices(CTRunRef r, CFRange q, long *i);
CTTypesetterRef CTTypesetterCreateWithAttributedString(NSAttributedString *a);
long CTTypesetterSuggestLineBreak(CTTypesetterRef t, long s, double w);
CTFramesetterRef CTFramesetterCreateWithAttributedString(NSAttributedString *a);
CTFrameRef CTFramesetterCreateFrame(CTFramesetterRef f, CFRange r, CGPathRef p, NSDictionary *a);
NSArray *CTFrameGetLines(CTFrameRef f);
CFRange CTFrameGetVisibleStringRange(CTFrameRef f);
void CTFrameDraw(CTFrameRef f, CGContextRef c);

// ---------------------------------------------------------------- key-value observing, controllers, stacks
@interface NSObject (Observing)
- (void)addObserver:(id)o forKeyPath:(NSString *)k options:(NSUInteger)opts context:(void *)c;
- (void)removeObserver:(id)o forKeyPath:(NSString *)k;
- (NSMutableArray *)mutableArrayValueForKey:(NSString *)k;
- (id)valueForKeyPath:(NSString *)k;
- (void)setValue:(id)v forKeyPath:(NSString *)k;
- (NSDictionary *)infoForBinding:(NSString *)b;
@end
@interface NSSet : NSObject
+ (instancetype)setWithObjects:(id)o, ...;
@end
@interface NSPredicate : NSObject
+ (NSPredicate *)predicateWithFormat:(NSString *)f, ...;
@end
@interface NSObjectController : NSObject
@property (strong) id content;
@property (readonly) id selection;
@property (readonly) NSArray *selectedObjects;
@property (strong) Class objectClass;
@end
@interface NSArrayController : NSObjectController
@property (readonly) id arrangedObjects;
@property (strong) NSPredicate *filterPredicate;
@property NSUInteger selectionIndex;
- (BOOL)setSelectionIndexes:(NSIndexSet *)i;
- (void)addObject:(id)o;
- (void)removeObject:(id)o;
@end
@interface NSUserDefaultsController : NSObject
+ (instancetype)sharedUserDefaultsController;
@end
@interface NSUserDefaults : NSObject
+ (NSUserDefaults *)standardUserDefaults;
- (void)setObject:(id)o forKey:(NSString *)k;
- (void)removeObjectForKey:(NSString *)k;
@end
@interface NSStackView (More)
+ (instancetype)stackViewWithViews:(NSArray *)v;
- (NSArray *)arrangedSubviews;
- (void)removeArrangedSubview:(NSView *)v;
@property NSInteger distribution;
@property NSInteger orientation;
@property CGFloat spacing;
@end
@interface NSView (Layout)
@property BOOL translatesAutoresizingMaskIntoConstraints;
@property (getter=isHidden) BOOL hidden;
- (void)layoutSubtreeIfNeeded;
@end

// ---------------------------------------------------------------- containers
@interface NSSplitView : NSView
@property (getter=isVertical) BOOL vertical;
@property NSInteger dividerStyle;
@property (weak) id delegate;
@property (readonly) CGFloat dividerThickness;
- (void)adjustSubviews;
- (BOOL)isSubviewCollapsed:(NSView *)v;
- (void)setPosition:(CGFloat)p ofDividerAtIndex:(NSInteger)i;
- (void)setHoldingPriority:(float)p forSubviewAtIndex:(NSInteger)i;
@end
@interface NSTabViewItem : NSObject
- (instancetype)initWithIdentifier:(id)i;
@property (copy) NSString *label;
@property (strong) NSView *view;
@property (strong) id identifier;
@end
@interface NSTabView : NSView
@property (weak) id delegate;
@property (readonly) NSTabViewItem *selectedTabViewItem;
@property (readonly) NSRect contentRect;
- (void)addTabViewItem:(NSTabViewItem *)i;
- (void)removeTabViewItem:(NSTabViewItem *)i;
- (void)selectTabViewItemWithIdentifier:(id)i;
@end
@interface NSBox : NSView
@property (copy) NSString *title;
@property (strong) NSView *contentView;
@property NSUInteger boxType;
@end

// ---------------------------------------------------------------- toolbars
@interface NSToolbar : NSObject
- (instancetype)initWithIdentifier:(NSString *)i;
@property (weak) id delegate;
@property (getter=isVisible) BOOL visible;
@property NSUInteger displayMode;
@property (readonly) NSArray *items;
@property (readonly) NSArray *visibleItems;
- (void)insertItemWithItemIdentifier:(NSString *)i atIndex:(NSInteger)n;
- (void)removeItemAtIndex:(NSInteger)n;
@end
@interface NSToolbarItem : NSObject
- (instancetype)initWithItemIdentifier:(NSString *)i;
@property (readonly) NSString *itemIdentifier;
@property (copy) NSString *label;
@property (strong) NSImage *image;
@property (strong) NSView *view;
@property (weak) id target;
@property SEL action;
@property (getter=isEnabled) BOOL enabled;
@property NSSize minSize, maxSize;
@end
@interface NSWindow (Toolbar)
@property (strong) NSToolbar *toolbar;
@end
@interface NSImage (Symbols)
+ (NSImage *)imageWithSystemSymbolName:(NSString *)n accessibilityDescription:(NSString *)d;
@end

// ---------------------------------------------------------------- pasteboards, drag and drop
@interface NSPasteboard : NSObject
+ (NSPasteboard *)pasteboardWithName:(NSString *)n;
- (NSInteger)clearContents;
- (BOOL)setString:(NSString *)s forType:(NSString *)t;
- (NSString *)stringForType:(NSString *)t;
- (id)propertyListForType:(NSString *)t;
- (NSInteger)declareTypes:(NSArray *)t owner:(id)o;
- (NSArray *)types;
- (NSArray *)pasteboardItems;
- (NSString *)availableTypeFromArray:(NSArray *)a;
- (BOOL)writeObjects:(NSArray *)o;
- (NSArray *)readObjectsForClasses:(NSArray *)c options:(NSDictionary *)o;
@end
@interface NSPasteboardItem : NSObject
- (BOOL)setString:(NSString *)s forType:(NSString *)t;
- (NSString *)stringForType:(NSString *)t;
@end
@interface NSDraggingItem : NSObject
- (instancetype)initWithPasteboardWriter:(id)w;
- (void)setDraggingFrame:(NSRect)f contents:(id)c;
@end
@interface NSURL : NSObject
@property (readonly) NSString *path, *absoluteString;
+ (NSURL *)URLWithString:(NSString *)s;
+ (NSURL *)fileURLWithPath:(NSString *)p;
- (NSString *)path;
- (NSString *)lastPathComponent;
@end
@interface NSObject (DraggingInfo)
- (NSPasteboard *)draggingPasteboard;
- (NSPoint)draggingLocation;
- (id)draggingSource;
- (NSUInteger)draggingSourceOperationMask;
@end
@interface NSView (Dragging)
- (void)registerForDraggedTypes:(NSArray *)t;
- (id)beginDraggingSessionWithItems:(NSArray *)i event:(NSEvent *)e source:(id)s;
@end
@interface NSArray (Joining)
- (NSString *)componentsJoinedByString:(NSString *)s;
@end
extern NSString *const NSPasteboardTypeString, *const NSPasteboardTypeFileURL, *const NSFilenamesPboardType,
    *const NSStringPboardType, *const NSPasteboardTypeURL;

// ---------------------------------------------------------------- predicate editors, popovers, animations
@interface NSValue : NSObject
+ (NSValue *)valueWithRect:(NSRect)r;
@end
@interface NSView (Removing)
- (void)removeFromSuperview;
@end
@interface NSWindow (Frame)
@property (readonly) NSRect frame;
@end
@interface NSPredicate (Format)
@property (readonly) NSString *predicateFormat;
@end
@interface NSExpression : NSObject
+ (NSExpression *)expressionForKeyPath:(NSString *)p;
+ (NSExpression *)expressionForConstantValue:(id)v;
@end
@interface NSPredicateEditorRowTemplate : NSObject
- (instancetype)initWithLeftExpressions:(NSArray *)l rightExpressionAttributeType:(NSUInteger)t modifier:(NSUInteger)m
                              operators:(NSArray *)o options:(NSUInteger)f;
- (instancetype)initWithLeftExpressions:(NSArray *)l rightExpressions:(NSArray *)r modifier:(NSUInteger)m
                              operators:(NSArray *)o options:(NSUInteger)f;
- (instancetype)initWithCompoundTypes:(NSArray *)t;
- (NSArray *)templateViews;
@end
@interface NSRuleEditor : NSControl
@property CGFloat rowHeight;
@property (readonly) NSInteger numberOfRows;
@property BOOL canRemoveAllRows;
- (void)addRow:(id)s;
@end
@interface NSPredicateEditor : NSRuleEditor
@property (copy) NSArray *rowTemplates;
@end
@interface NSPopover : NSObject
@property (strong) NSViewController *contentViewController;
@property (weak) id delegate;
@property NSInteger behavior;
@property (readonly) BOOL isShown;
- (void)showRelativeToRect:(NSRect)r ofView:(NSView *)v preferredEdge:(NSUInteger)e;
@end
@interface NSAnimation : NSObject
@property (weak) id delegate;
@property NSUInteger animationBlockingMode;
@property float currentProgress;
@property (readonly) BOOL isAnimating;
- (instancetype)initWithDuration:(double)d animationCurve:(NSUInteger)c;
- (void)startAnimation;
@end
@interface NSViewAnimation : NSAnimation
- (instancetype)initWithViewAnimations:(NSArray *)a;
@end
extern NSString *const NSViewAnimationTargetKey, *const NSViewAnimationEndFrameKey, *const NSViewAnimationEffectKey,
    *const NSViewAnimationFadeOutEffect;

// ---------------------------------------------------------------- bitmaps
@interface NSData : NSObject
@property (readonly) NSUInteger length;
@end
@interface NSColor (Parts)
@property (readonly) CGFloat redComponent, greenComponent, blueComponent, alphaComponent;
@end
@interface NSBitmapImageRep : NSObject
- (instancetype)initWithBitmapDataPlanes:(unsigned char **)p pixelsWide:(NSInteger)w pixelsHigh:(NSInteger)h
    bitsPerSample:(NSInteger)b samplesPerPixel:(NSInteger)s hasAlpha:(BOOL)a isPlanar:(BOOL)i
    colorSpaceName:(NSString *)c bytesPerRow:(NSInteger)r bitsPerPixel:(NSInteger)n;
+ (instancetype)imageRepWithData:(NSData *)d;
@property (readonly) NSInteger pixelsWide, pixelsHigh, bytesPerRow, bitsPerPixel, samplesPerPixel;
@property (readonly) BOOL hasAlpha;
@property (readonly) unsigned char *bitmapData;
- (NSColor *)colorAtX:(NSInteger)x y:(NSInteger)y;
- (void)setColor:(NSColor *)c atX:(NSInteger)x y:(NSInteger)y;
- (NSData *)representationUsingType:(NSUInteger)t properties:(NSDictionary *)p;
@end
@interface NSGraphicsContext (Bitmaps)
+ (NSGraphicsContext *)graphicsContextWithBitmapImageRep:(NSBitmapImageRep *)r;
+ (void)setCurrentContext:(NSGraphicsContext *)c;
+ (void)saveGraphicsState;
+ (void)restoreGraphicsState;
@end
@interface NSImage (Representations)
- (instancetype)initWithSize:(NSSize)s;
- (instancetype)initWithData:(NSData *)d;
- (void)addRepresentation:(NSBitmapImageRep *)r;
- (NSData *)TIFFRepresentation;
@property (readonly) NSArray *representations;
@property (readonly) NSSize size;
@end
@interface NSView (Caching)
- (NSBitmapImageRep *)bitmapImageRepForCachingDisplayInRect:(NSRect)r;
- (void)cacheDisplayInRect:(NSRect)r toBitmapImageRep:(NSBitmapImageRep *)b;
- (NSData *)dataWithPDFInsideRect:(NSRect)r;
@end
extern NSString *const NSCalibratedRGBColorSpace;

// ---------------------------------------------------------------- constraints
@interface NSLayoutConstraint (Making)
+ (NSLayoutConstraint *)constraintWithItem:(id)a attribute:(NSInteger)x relatedBy:(NSInteger)r toItem:(id)b
                                 attribute:(NSInteger)y multiplier:(CGFloat)m constant:(CGFloat)c;
- (void)setActive:(BOOL)on;
@end
@interface NSView (Sizes)
@property (readonly) NSSize intrinsicContentSize;
- (void)invalidateIntrinsicContentSize;
@end

// ---------------------------------------------------------------- documents
@class NSError;
@interface NSUndoManager (Targets)
- (id)prepareWithInvocationTarget:(id)t;
@end
@interface NSWindowController (Windows)
- (instancetype)initWithWindow:(NSWindow *)w;
@end
@interface NSDocument : NSObject
- (instancetype)initWithContentsOfURL:(NSURL *)u ofType:(NSString *)t error:(NSError **)e;
- (void)addWindowController:(NSWindowController *)c;
- (void)saveDocument:(id)s;
- (BOOL)writeSafelyToURL:(NSURL *)u ofType:(NSString *)t forSaveOperation:(NSUInteger)o error:(NSError **)e;
@property (readonly) BOOL isDocumentEdited;
@property (strong) NSUndoManager *undoManager;
@end
@interface NSDocumentController : NSObject
+ (instancetype)sharedDocumentController;
- (void)addDocument:(NSDocument *)d;
@end
@interface NSString (Files)
- (NSData *)dataUsingEncoding:(NSUInteger)e;
- (instancetype)initWithData:(NSData *)d encoding:(NSUInteger)e;
- (BOOL)writeToFile:(NSString *)p atomically:(BOOL)a encoding:(NSUInteger)e error:(NSError **)r;
+ (instancetype)stringWithContentsOfFile:(NSString *)p encoding:(NSUInteger)e error:(NSError **)r;
@end
@interface NSObject (Delays)
- (void)performSelector:(SEL)s withObject:(id)o afterDelay:(double)d;
@end
@interface NSWindow (Closing)
- (void)performClose:(id)s;
@property (readonly) BOOL isVisible;
@end
extern int setxattr(const char *, const char *, const void *, unsigned long, unsigned int, int);
extern long getxattr(const char *, const char *, void *, unsigned long, unsigned int, int);

// ---------------------------------------------------------------- printing
@interface NSColor (Printing)
+ (NSColor *)redColor;
@end
@interface NSProcessInfo (Printing)
- (NSArray *)arguments;
@end
@interface NSMutableString : NSString
- (void)appendFormat:(NSString *)f, ...;
@end
@interface NSData (Printing)
- (BOOL)writeToFile:(NSString *)p atomically:(BOOL)a;
@end
@interface NSMutableData : NSData
+ (instancetype)data;
@end
@interface NSPrintInfo : NSObject
+ (NSPrintInfo *)sharedPrintInfo;
- (NSMutableDictionary *)dictionary;
@property NSSize paperSize;
@property NSInteger orientation;
@property CGFloat leftMargin, rightMargin, topMargin, bottomMargin;
@property (getter=isVerticallyCentered) BOOL verticallyCentered;
@end
@interface NSPrintOperation : NSObject
+ (NSPrintOperation *)printOperationWithView:(NSView *)v printInfo:(NSPrintInfo *)i;
+ (NSPrintOperation *)currentOperation;
@property BOOL showsPrintPanel;
@property (copy) NSString *jobTitle;
@property (readonly) NSInteger currentPage;
- (BOOL)runOperation;
@end
extern NSString *const NSPrintHeaderAndFooter;
@interface NSView (Printing)
- (NSData *)dataWithPDFInsideRect:(NSRect)r;
- (BOOL)knowsPageRange:(NSRange *)r;
- (NSRect)rectForPage:(NSInteger)n;
- (void)drawPageBorderWithSize:(NSSize)s;
@end
typedef struct CGDataConsumer *CGDataConsumerRef;
CGDataConsumerRef CGDataConsumerCreateWithCFData(id data);
CGContextRef CGPDFContextCreate(CGDataConsumerRef c, const NSRect *box, id about);
void CGPDFContextBeginPage(CGContextRef c, id about);
void CGPDFContextEndPage(CGContextRef c);
void CGPDFContextClose(CGContextRef c);

@interface NSSound : NSObject
+ (NSSound *)soundNamed:(NSString *)n;
- (BOOL)play;
- (BOOL)stop;
- (BOOL)isPlaying;
@property BOOL loops;
@property float volume;
@property double currentTime;
@property (readonly) double duration;
@property (weak) id delegate;
@end
void NSBeep(void);

/* collection views */
typedef struct NSEdgeInsets { CGFloat top, left, bottom, right; } NSEdgeInsets;
@protocol NSCopying @end
@interface NSIndexPath : NSObject
+ (NSIndexPath *)indexPathForItem:(NSInteger)i inSection:(NSInteger)s;
@property (readonly) NSInteger item, section;
@end
@interface NSCollectionViewLayoutAttributes : NSObject <NSCopying>
+ (instancetype)layoutAttributesForItemWithIndexPath:(NSIndexPath *)p;
@property NSRect frame;
@property NSInteger zIndex;
@property CGFloat alpha;
@property (strong) NSIndexPath *indexPath;
@property (readonly) NSInteger representedElementCategory;
@end
@interface NSCollectionViewLayout : NSObject
@property (readonly, weak) id collectionView;
@property (readonly) NSSize collectionViewContentSize;
- (void)prepareLayout;
- (void)invalidateLayout;
- (NSArray *)layoutAttributesForElementsInRect:(NSRect)r;
- (NSCollectionViewLayoutAttributes *)layoutAttributesForItemAtIndexPath:(NSIndexPath *)p;
@end
@interface NSCollectionViewFlowLayout : NSCollectionViewLayout
@property NSSize itemSize, headerReferenceSize, footerReferenceSize;
@property CGFloat minimumLineSpacing, minimumInteritemSpacing;
@property NSEdgeInsets sectionInset;
@property NSInteger scrollDirection;
@end
@interface NSCollectionViewItem : NSViewController
@property (strong) id representedObject;
- (void)loadView;
@property (getter=isSelected) BOOL selected;
@property (readonly, weak) id collectionView;
@property (weak) NSTextField *textField;
- (void)prepareForReuse;
@end
@interface NSCollectionView : NSView
@property (weak) id dataSource, delegate;
@property (strong) NSCollectionViewLayout *collectionViewLayout;
@property (getter=isSelectable) BOOL selectable;
@property BOOL allowsMultipleSelection;
@property (copy) NSSet *selectionIndexPaths;
@property (copy) NSArray *backgroundColors;
- (void)registerClass:(Class)c forItemWithIdentifier:(NSString *)i;
- (void)registerClass:(Class)c forSupplementaryViewOfKind:(NSString *)k withIdentifier:(NSString *)i;
- (NSCollectionViewItem *)makeItemWithIdentifier:(NSString *)i forIndexPath:(NSIndexPath *)p;
- (NSView *)makeSupplementaryViewOfKind:(NSString *)k withIdentifier:(NSString *)i forIndexPath:(NSIndexPath *)p;
- (void)reloadData;
- (NSCollectionViewItem *)itemAtIndexPath:(NSIndexPath *)p;
- (NSArray *)visibleItems;
- (NSIndexPath *)indexPathForItem:(NSCollectionViewItem *)i;
- (NSIndexPath *)indexPathForItemAtPoint:(NSPoint)p;
- (void)insertItemsAtIndexPaths:(NSSet *)p;
- (void)deleteItemsAtIndexPaths:(NSSet *)p;
- (void)performBatchUpdates:(void (^)(void))u completionHandler:(void (^)(BOOL))h;
- (void)scrollToItemsAtIndexPaths:(NSSet *)p scrollPosition:(NSUInteger)s;
@end
extern NSString *const NSCollectionElementKindSectionHeader;
@interface NSSet (One)
+ (instancetype)setWithObject:(id)o;
@end
@interface NSMutableSet : NSSet
- (void)addObject:(id)o;
@end
@interface NSArray (Sorting)
- (NSArray *)sortedArrayUsingSelector:(SEL)s;
@end
@interface NSButton (Making)
+ (instancetype)buttonWithTitle:(NSString *)t target:(id)o action:(SEL)a;
@end

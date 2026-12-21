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

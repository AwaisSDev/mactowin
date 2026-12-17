/* The part of Apple's CoreText headers that mactowin implements (mactowin's Swift SDK). */
#pragma once
#include <CoreGraphics/CoreGraphics.h>
#include <Foundation/Foundation.h>

CF_ASSUME_NONNULL_BEGIN
typedef const struct CF_BRIDGED_TYPE(id) __CFString *CFStringRef;
typedef const struct CF_BRIDGED_TYPE(NSAttributedString) __CFAttributedString *CFAttributedStringRef;
typedef const struct CF_BRIDGED_TYPE(id) __CFDictionary *CFDictionaryRef;
typedef struct { long location; long length; } CFRange;
typedef const struct CF_BRIDGED_TYPE(NSFont) __CTFont *CTFontRef;
typedef const struct CF_BRIDGED_TYPE(id) __CTLine *CTLineRef;
typedef const struct CF_BRIDGED_TYPE(id) __CTFramesetter *CTFramesetterRef;
typedef const struct CF_BRIDGED_TYPE(id) __CTFrame *CTFrameRef;

extern CTFontRef CTFontCreateWithName(CFStringRef name, CGFloat size, const CGAffineTransform * _Nullable matrix) CF_RETURNS_RETAINED;
extern CGFloat CTFontGetSize(CTFontRef font);
extern CTLineRef CTLineCreateWithAttributedString(CFAttributedStringRef attrString) CF_RETURNS_RETAINED;
extern void CTLineDraw(CTLineRef line, CGContextRef context);
extern double CTLineGetTypographicBounds(CTLineRef line, CGFloat * _Nullable ascent, CGFloat * _Nullable descent, CGFloat * _Nullable leading);
extern CTFramesetterRef CTFramesetterCreateWithAttributedString(CFAttributedStringRef attrString) CF_RETURNS_RETAINED;
extern CTFrameRef CTFramesetterCreateFrame(CTFramesetterRef framesetter, CFRange stringRange, CGPathRef path, CFDictionaryRef _Nullable frameAttributes) CF_RETURNS_RETAINED;
extern void CTFrameDraw(CTFrameRef frame, CGContextRef context);
extern const CFStringRef kCTFontAttributeName;
extern const CFStringRef kCTForegroundColorAttributeName;
CF_ASSUME_NONNULL_END
